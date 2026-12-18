// FlowPilot extension - service worker.
//
// Keeps one WebSocket to the FlowPilot app on this computer (ws://127.0.0.1:8002/ext/ws) and runs what the app asks:
//   cmd  {id, tabId, sessionId?, method, params}  a DevTools command for one of FlowPilot's OWN tabs (chrome.debugger)
//   job  {id, name, args}                         open / close / arrange FlowPilot's windows, attach, detach
// and pushes back the DevTools events of those tabs. The app's engine (Playwright) sees them as an ordinary Chrome.
// Only tabs FlowPilot opened itself are ever attached; the user's own tabs are never touched.

const VERSION = chrome.runtime.getManifest().version;
const DEFAULTS = { ports: [8002], enabled: true };
const PING_MS = 20000;
const RETRY_MS = 5000;

let ws = null;
let wsPort = null;
let connecting = false;
let lastError = "";
let connectedAt = null;
let lastCancel = null;           // the user pressed Cancel on Chrome's "is debugging this browser" bar
const attached = new Set();      // tabIds the debugger is attached to
let owned = new Set();           // FlowPilot's own tabs
let ownedLoaded = null;

function loadOwned() {
  if (!ownedLoaded) {
    ownedLoaded = chrome.storage.session.get("owned").then(({ owned: o }) => {
      for (const id of o || []) owned.add(id);
    });
  }
  return ownedLoaded;
}
function saveOwned() { return chrome.storage.session.set({ owned: [...owned] }); }
async function settings() { return chrome.storage.local.get(DEFAULTS); }

function send(msg) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    try { ws.send(JSON.stringify(msg)); } catch (e) { /* the close handler deals with it */ }
  }
}

function chromeProduct() {
  const m = /Chrome\/([\d.]+)/.exec(navigator.userAgent);
  return "Chrome/" + (m ? m[1] : "0");
}

function tryOpen(url, timeoutMs) {
  return new Promise((resolve) => {
    let done = false;
    let s;
    try { s = new WebSocket(url); } catch (e) { resolve(null); return; }
    const finish = (v) => { if (!done) { done = true; clearTimeout(t); resolve(v); } };
    const t = setTimeout(() => { try { s.close(); } catch (e) { /* ignore */ } finish(null); }, timeoutMs);
    s.onopen = () => finish(s);
    s.onerror = () => finish(null);
    s.onclose = () => finish(null);
  });
}

async function connect() {
  if (connecting || (ws && ws.readyState <= WebSocket.OPEN)) return;
  connecting = true;               // before any await: start-up, install and the alarm may all call this at once
  const { ports, enabled } = await settings();
  if (!enabled) { connecting = false; lastError = "Switched off in the FlowPilot window"; updateBadge(); return; }
  try {
    await loadOwned();
    for (const port of ports) {
      const sock = await tryOpen(`ws://127.0.0.1:${port}/ext/ws`, 2500);
      if (sock) { adopt(sock, port); return; }
    }
    lastError = "The FlowPilot app is not running on this computer";
  } finally {
    connecting = false;
    updateBadge();
    if (!ws) setTimeout(connect, RETRY_MS);
  }
}

function adopt(sock, port) {
  ws = sock;
  wsPort = port;
  lastError = "";
  connectedAt = Date.now();
  sock.onmessage = (ev) => onServerMessage(ev.data);
  sock.onerror = () => {};
  sock.onclose = (ev) => {
    if (ws !== sock) return;
    ws = null;
    connectedAt = null;
    const busy = ev && ev.code === 4409;
    lastError = busy ? "Another Chrome is already connected to FlowPilot" : "The FlowPilot app closed the connection";
    detachAll();                 // nothing controls FlowPilot's tabs while the app is away
    updateBadge();
    setTimeout(connect, busy ? 30000 : RETRY_MS);
  };
  send({ type: "hello", protocol: 1, version: VERSION, product: chromeProduct(), userAgent: navigator.userAgent });
  updateBadge();
}

setInterval(() => send({ type: "ping", t: Date.now() }), PING_MS);

function cdpError(e) {
  const m = String((e && e.message) || e);
  try {
    const j = JSON.parse(m);
    if (j && j.message) return { code: j.code || -32000, message: j.message };
  } catch (x) { /* not JSON */ }
  return { code: -32000, message: m };
}

async function onServerMessage(data) {
  let msg;
  try { msg = JSON.parse(data); } catch (e) { return; }
  if (msg.type === "cmd") return runCmd(msg);
  if (msg.type === "job") return runJob(msg);
}

async function attach(tabId, fresh) {
  if (attached.has(tabId) && fresh) {
    try { await chrome.debugger.detach({ tabId }); } catch (e) { /* already gone */ }
    attached.delete(tabId);
  }
  if (attached.has(tabId)) return;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
  } catch (e) {
    if (!/already attached/i.test(String(e && e.message))) throw e;
    try { await chrome.debugger.detach({ tabId }); } catch (x) { /* ignore */ }
    await chrome.debugger.attach({ tabId }, "1.3");
  }
  attached.add(tabId);
}

async function runCmd({ id, tabId, sessionId, method, params }) {
  try {
    await loadOwned();
    if (!owned.has(tabId)) throw new Error("This is not a FlowPilot tab.");
    if (!attached.has(tabId)) await attach(tabId, false);
    const target = sessionId ? { tabId, sessionId } : { tabId };
    const result = await chrome.debugger.sendCommand(target, method, params || {});
    send({ type: "res", id, result: result || {} });
  } catch (e) {
    send({ type: "res", id, error: cdpError(e) });
  }
}

function boundsOf(win) {
  return { left: win.left, top: win.top, width: win.width, height: win.height, windowState: win.state };
}

// No tab groups (the user, 2026-10-29: "we do not want to create a group on chrome"). Older versions put every
// FlowPilot tab in a green "FlowPilot" group; this takes those tabs out of their groups (an empty group goes away).
async function ungroupFlowPilot() {
  try {
    const groups = await chrome.tabGroups.query({ title: "FlowPilot" });
    for (const g of groups) {
      const tabs = await chrome.tabs.query({ groupId: g.id });
      if (tabs.length) await chrome.tabs.ungroup(tabs.map((t) => t.id));
    }
  } catch (e) { /* nothing to clean */ }
}

async function existingOwned() {
  await loadOwned();
  const out = [];
  for (const tabId of [...owned]) {
    try {
      const tab = await chrome.tabs.get(tabId);
      out.push({ tabId, url: tab.url || "", title: tab.title || "", windowId: tab.windowId });
    } catch (e) {
      owned.delete(tabId);
    }
  }
  await saveOwned();
  return out;
}

async function detachAll() {
  for (const tabId of [...attached]) {
    try { await chrome.debugger.detach({ tabId }); } catch (e) { /* ignore */ }
    attached.delete(tabId);
  }
}

const JOBS = {
  async listTabs() { return { tabs: await existingOwned() }; },

  async createTab({ url }) {
    await loadOwned();
    const win = await chrome.windows.create({ url: url || "about:blank", focused: false, type: "normal", width: 1280, height: 900 });
    const tab = win.tabs[0];
    owned.add(tab.id);
    await saveOwned();
    return { tabId: tab.id, url: tab.url || tab.pendingUrl || url, title: tab.title || "", windowId: win.id };
  },

  async attach({ tabId, fresh }) {
    await loadOwned();
    if (!owned.has(tabId)) throw new Error("This is not a FlowPilot tab.");
    await attach(tabId, !!fresh);
    const targets = await chrome.debugger.getTargets();
    const t = targets.find((x) => x.tabId === tabId);
    const tab = await chrome.tabs.get(tabId);
    return { tabId, targetId: t ? t.id : `tab-${tabId}`, url: tab.url || "", title: tab.title || "", windowId: tab.windowId };
  },

  async detach({ tabId }) {
    try { await chrome.debugger.detach({ tabId }); } catch (e) { /* ignore */ }
    attached.delete(tabId);
    return {};
  },

  async detachAll() { await detachAll(); return {}; },

  async closeTab({ tabId }) {
    owned.delete(tabId);
    await saveOwned();
    try { await chrome.tabs.remove(tabId); } catch (e) { /* already closed */ }
    return {};
  },

  async activateTab({ tabId }) {
    await chrome.tabs.update(tabId, { active: true });
    return {};
  },

  async focusTab({ tabId }) {
    const tab = await chrome.tabs.update(tabId, { active: true });
    const win = await chrome.windows.get(tab.windowId);
    await chrome.windows.update(tab.windowId, { focused: true, state: win.state === "minimized" ? "normal" : win.state });
    return {};
  },

  async windowForTab({ tabId }) {
    const tab = await chrome.tabs.get(tabId);
    const win = await chrome.windows.get(tab.windowId);
    return { windowId: win.id, bounds: boundsOf(win) };
  },

  async windowBounds({ windowId }) {
    return { bounds: boundsOf(await chrome.windows.get(windowId)) };
  },

  async setWindowBounds({ windowId, bounds }) {
    const b = bounds || {};
    if (b.windowState && b.windowState !== "normal") {
      await chrome.windows.update(windowId, { state: b.windowState });
      return {};
    }
    const upd = { state: "normal" };
    for (const k of ["left", "top", "width", "height"]) if (typeof b[k] === "number") upd[k] = Math.round(b[k]);
    await chrome.windows.update(windowId, upd);
    return {};
  },

  async eraseDownload({ id }) {
    try { await chrome.downloads.erase({ id }); } catch (e) { /* only the list entry */ }
    return {};
  },

  async status() { return localStatus(); },
};

async function runJob({ id, name, args }) {
  try {
    const fn = JOBS[name];
    if (!fn) throw new Error(`Unknown job ${name}`);
    const result = await fn(args || {});
    send({ type: "res", id, result: result || {} });
  } catch (e) {
    send({ type: "res", id, error: String((e && e.message) || e) });
  }
}

chrome.debugger.onEvent.addListener((source, method, params) => {
  if (source.tabId == null || !owned.has(source.tabId)) return;
  if (method === "Page.downloadWillBegin" && params && params.url) watchDownload(params.url, params.guid);
  send({ type: "event", tabId: source.tabId, sessionId: source.sessionId, method, params });
});

// Downloads a FlowPilot tab starts (Flow's Download menu). The app decides whether it takes the file (it does only
// while it is waiting for one); the extension says where Chrome saved it and when it is complete.
const dlByUrl = new Map();       // url -> {guid, at}       from the DevTools event
const dlById = new Map();        // chrome download id -> guid
const recentCreated = [];        // [{id, url, at}]  a download may be created before the DevTools event arrives

function watchDownload(url, guid) {
  dlByUrl.set(url, { guid, at: Date.now() });
  for (const c of recentCreated) if (c.url === url && !dlById.has(c.id)) bindDownload(c.id, guid);
  setTimeout(() => dlByUrl.delete(url), 10 * 60 * 1000);
}

function bindDownload(id, guid) {
  dlById.set(id, guid);
  send({ type: "download", guid, id, state: "in_progress" });
}

chrome.downloads.onCreated.addListener((item) => {
  const hit = dlByUrl.get(item.url) || dlByUrl.get(item.finalUrl);
  if (hit) bindDownload(item.id, hit.guid);
  recentCreated.push({ id: item.id, url: item.url, at: Date.now() });
  while (recentCreated.length > 30) recentCreated.shift();
});

chrome.downloads.onChanged.addListener(async (delta) => {
  const guid = dlById.get(delta.id);
  if (!guid || !delta.state) return;
  if (delta.state.current === "complete") {
    const [item] = await chrome.downloads.search({ id: delta.id });
    send({ type: "download", guid, id: delta.id, state: "complete", filename: item ? item.filename : null,
           totalBytes: item ? item.totalBytes : 0 });
    dlById.delete(delta.id);
  } else if (delta.state.current === "interrupted") {
    send({ type: "download", guid, id: delta.id, state: "interrupted", error: delta.error ? delta.error.current : null });
    dlById.delete(delta.id);
  }
});

chrome.debugger.onDetach.addListener((source, reason) => {
  if (source.tabId == null) return;
  attached.delete(source.tabId);
  if (reason === "canceled_by_user") lastCancel = Date.now();
  if (owned.has(source.tabId)) send({ type: "detached", tabId: source.tabId, reason });
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  await loadOwned();
  if (!owned.has(tabId)) return;
  owned.delete(tabId);
  attached.delete(tabId);
  await saveOwned();
  send({ type: "detached", tabId, reason: "target_closed" });
});

chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (!owned.has(tabId) || !(change.url || change.title)) return;
  send({ type: "tab", tabId, url: tab.url || "", title: tab.title || "", windowId: tab.windowId });
});

function localStatus() {
  return {
    connected: !!(ws && ws.readyState === WebSocket.OPEN),
    port: wsPort,
    connectedAt,
    lastError,
    lastCancel,
    version: VERSION,
    ownedTabs: [...owned],
    attachedTabs: [...attached],
  };
}

function updateBadge() {
  const on = !!(ws && ws.readyState === WebSocket.OPEN);
  chrome.action.setBadgeText({ text: on ? "" : "off" });
  chrome.action.setBadgeBackgroundColor({ color: on ? "#199E70" : "#D95926" });
  chrome.action.setTitle({ title: on ? "FlowPilot - connected" : `FlowPilot - ${lastError || "not connected"}` });
}

// the popup / side panel
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    if (msg && msg.type === "status") return reply(localStatus());
    if (msg && msg.type === "reconnect") {
      await chrome.storage.local.set({ enabled: true });
      try { if (ws) ws.close(); } catch (e) { /* ignore */ }
      ws = null;
      await connect();
      return reply(localStatus());
    }
    if (msg && msg.type === "pause") {
      await chrome.storage.local.set({ enabled: false });
      try { if (ws) ws.close(); } catch (e) { /* ignore */ }
      await detachAll();
      lastError = "Switched off in the FlowPilot window";
      updateBadge();
      return reply(localStatus());
    }
    if (msg && msg.type === "sidepanel") {
      try { await chrome.sidePanel.open({ windowId: msg.windowId }); } catch (e) { /* needs a click */ }
      return reply({});
    }
    reply({});
  })();
  return true;
});

chrome.alarms.create("flowpilot-keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(() => { if (!ws) connect(); });
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
ungroupFlowPilot();
connect();
