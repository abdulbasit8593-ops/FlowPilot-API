// FlowPilot popup / side panel: what the extension and the FlowPilot app are doing, in plain words.
const $ = (id) => document.getElementById(id);
if (location.search.includes("panel") || window.innerWidth > 420) document.body.classList.add("panel");

let port = 8002;
const api = (path, opts) => fetch(`http://127.0.0.1:${port}${path}`, opts).then((r) => r.json());
const ask = (msg) => new Promise((res) => chrome.runtime.sendMessage(msg, (r) => res(r || {})));

function set(id, text, cls) {
  const el = $(id);
  el.textContent = text;
  if (cls !== undefined) el.className = el.className.replace(/\b(good|warn|bad)\b/g, "").trim() + (cls ? " " + cls : "");
}

async function refresh() {
  const local = await ask({ type: "status" });
  if (local.port) port = local.port;
  const on = !!local.connected;
  $("live").className = "live " + (on ? "on" : "off");
  $("connDot").className = "dot " + (on ? "on" : "off");
  set("connText", on ? "Connected to FlowPilot" : "Not connected");
  $("cancelNote").hidden = !(local.lastCancel && Date.now() - local.lastCancel < 30 * 60 * 1000);
  if (!on) {
    $("connSub").textContent = (local.lastError || "Waiting for the FlowPilot app") +
      ". Start it with start_flowpilot.bat in the FlowPilot-Extension folder; this connects by itself.";
    for (const id of ["dataMode", "acct", "tabs"]) set(id, "-", "");
    for (const id of ["dataSub", "credits", "tabSub"]) $(id).textContent = "";
    $("showFlow").disabled = true;
    return;
  }
  $("showFlow").disabled = false;
  $("connSub").textContent = `The app on this computer (port ${port}) works in Google Flow through this Chrome.`;
  try {
    const st = await api("/api/ext/status");
    const shared = st.data && st.data.mode === "shared";
    set("dataMode", shared ? "Your data" : "TEST data", shared ? "good" : "warn");
    $("dataSub").textContent = shared ? "Your real kits and projects"
      : "The old FlowPilot is running, so this one uses a test folder";
    const n = (st.relay && st.relay.tabs ? st.relay.tabs.length : 0);
    set("tabs", st.browser && st.browser.connected ? `${n} tab${n === 1 ? "" : "s"} open` : "Not started yet",
      st.browser && st.browser.connected ? "good" : "warn");
    const gen = st.browser && st.browser.generationTab;
    $("tabSub").textContent = gen ? gen.replace(/^https:\/\//, "").slice(0, 60) : "Opens by itself when work starts";
  } catch (e) {
    set("dataMode", "-", "");
  }
  try {
    const a = (await api("/api/account")).account || {};
    set("acct", a.email || "Not read yet", a.email ? "" : "warn");
    $("credits").textContent = a.credits != null ? `${a.credits} credits` : "";
  } catch (e) { /* the app answers later */ }
}

$("showFlow").onclick = async () => {
  try {
    const r = await api("/api/ext/show-flow", { method: "POST" });
    if (!r.success) $("tabSub").textContent = r.error || "No FlowPilot tab yet";
  } catch (e) { /* not connected */ }
};
$("openDash").onclick = () => chrome.tabs.create({ url: `http://127.0.0.1:${port}/` });
$("openKits").onclick = () => chrome.tabs.create({ url: `http://127.0.0.1:${port}/kits` });
$("reconnect").onclick = async () => { await ask({ type: "reconnect" }); refresh(); };
$("pause").onclick = async () => { await ask({ type: "pause" }); refresh(); };
$("panel").onclick = async () => {
  const win = await chrome.windows.getCurrent();
  try { await chrome.sidePanel.open({ windowId: win.id }); window.close(); } catch (e) { /* older Chrome */ }
};

refresh();
setInterval(refresh, 3000);
