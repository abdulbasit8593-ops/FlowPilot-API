// The Document tab (the user, 2026-10-27): "the original script of ours ... highlighted where the B Roll will be appearing
// and on hovering or clicking over this highlighted text will be the claude thinking visible ... The user can select the
// text himself and add a b roll ... This tab will later down the road will become the thinking canvas for me".
// Two sub-tabs: Script (our script with Claude's spans from document.json, the user's b-roll requests, a margin of the
// pictures beside each paragraph) and Instructions (claude_instructions.md, the same file as the box on the other tabs).
// Hover a highlight: a quick card. Click: everything in the viewer column (thinking, reference frames, frames made).
// Select words: "B-roll here" writes a request to requests/broll_requests.json for Claude. Claude writes the data; the
// page polls it every 3 s (docs/DOCUMENT_TAB.md). Offsets on the page are UTF-16 (the server converts).
import {S, UI, section} from './store.js';
import {$, api, esc, icon, store as LS, ago} from './util.js';
import * as VW from './viewer.js';

const A = p => `/api/kits/${encodeURIComponent(S.slug)}/${p}`;
const D = {data: null, loading: false, polling: false, tab: 'script', filter: 'all', cur: null, pending: null, composing: false,
           hoverTimer: 0, hideTimer: 0, instrTimer: 0, instrState: '', instrDirty: false, matches: 0};
const KIND = {hook: {label: 'Hook', ic: 'sparkle'}, broll: {label: 'B-roll', ic: 'film-strip'}, avatar: {label: 'Avatar', ic: 'microphone'},
              product: {label: 'Product', ic: 'image'}, graphic: {label: 'Graphic', ic: 'squares-four'}};
const STATUS = {idea: 'Idea', planned: 'Planned', frame: 'Frame made', video: 'Video made', approved: 'Approved'};
const FILT = [['all', 'All'], ['broll', 'B-rolls'], ['hook', 'Hooks'], ['product', 'Product'], ['graphic', 'Graphics'], ['avatar', 'Avatar'], ['requests', 'Your requests']];
const HEAD_RE = /^\s*(#{1,3}\s.*|(hook|section|part)\s*\d+[a-z]?|main\s*body|body|cta|call to action|intro|outro|ending|close)\s*[-–—:]?\s*$/i;

export const isOn = () => (section() || {}).view === 'document';
const spans = () => (D.data ? D.data.spans : []);
const reqs = () => (D.data ? D.data.requests.filter(r => r.status === 'new') : []);
const byId = id => spans().find(s => s.id === id) || (D.data ? D.data.requests.find(r => r.id === id) : null) || null;
const isReq = x => x && !('kind' in x);

// ---------------------------------------------------------------- data
async function load() {
  if (D.loading) return;
  D.loading = true;
  try { D.data = await api(A('document')); }
  catch (e) { UI.toast(`Document not loaded: ${e.message}`, 'bad'); }
  finally { D.loading = false; }
  if (isOn()) renderAll();
}
export async function poll(force) {
  if (!isOn() || D.polling || !D.data) return;
  D.polling = true;
  try {
    const d = await api(A(`document?since=${encodeURIComponent(D.data.rev)}`));
    if (!d.same) {
      const instrBefore = D.data.instructions;
      D.data = d;
      if (D.tab === 'script') renderScript(true);
      else if (!D.instrDirty && document.activeElement !== $('#dinstr-ta') && d.instructions.text !== instrBefore.text) { const ta = $('#dinstr-ta'); if (ta) ta.value = d.instructions.text; }
      if (!$('#dinsp').contains(document.activeElement)) renderInsp();
      renderBar(); UI.renderChrome();
    }
  } catch (e) { /* the next poll tries again */ } finally { D.polling = false; }
}
export const counts = () => ({spans: spans().length, requests: reqs().length});

// ---------------------------------------------------------------- entering and leaving
export function enter(tab, id) {
  if (tab === 'instructions' || tab === 'script') D.tab = tab; else D.tab = LS.get(`kit:${S.slug}:doc.tab`, 'script');
  if (id) D.cur = id;
}
export function entered() {
  document.documentElement.classList.add('doc-mode');
  $('#doc').hidden = false; $('#dinsp').hidden = false;
  if (!D.data) { renderLoading(); load(); return; }
  renderAll();
  if (D.cur) reveal(D.cur, true);
}
export function leave() {
  document.documentElement.classList.remove('doc-mode');
  $('#doc').hidden = true; $('#dinsp').hidden = true;
  hideCard(); hideAdd(); closeCompose();
  if (window.CSS && CSS.highlights) CSS.highlights.delete('docq');
}
export const hashPart = () => [D.tab, D.tab === 'script' ? D.cur : null].filter(Boolean);

function renderLoading() { $('#doc').innerHTML = '<div class="ss-note muted">Opening the document…</div>'; $('#dinsp').innerHTML = ''; renderBar(); }
function renderAll() { renderBar(); if (D.tab === 'script') renderScript(); else renderInstr(); renderInsp(); }
function setTab(t) {
  if (t === D.tab) return;
  D.tab = t; LS.set(`kit:${S.slug}:doc.tab`, t);
  hideAdd(); closeCompose(); hideCard();
  renderAll();
  UI.list && UI.list.sc.scrollTo({top: 0});
  UI.hash();
}

// ---------------------------------------------------------------- the bar: sub-tabs, filters, the status legend
export function renderBar() {
  const bar = $('#docbar');
  if (!bar) return;
  if (!isOn()) { bar.hidden = true; return; }
  bar.hidden = false;
  const d = D.data;
  const sp = spans();
  const n = k => k === 'all' ? sp.length + reqs().length : k === 'requests' ? reqs().length : sp.filter(s => s.kind === k).length;
  const tabs = `<div class="ss-views" role="tablist"><button class="chip${D.tab === 'script' ? ' on' : ''}" data-dtab="script" title="Our script, with Claude's b-roll plan on it (1)">${icon('note-pencil')}Script</button><button class="chip${D.tab === 'instructions' ? ' on' : ''}" data-dtab="instructions" title="Your standing instructions to Claude (2)">${icon('sparkle-fill')}Instructions</button></div>`;
  const upd = d && d.updated ? `Claude updated it ${ago(Date.parse(d.updated) / 1000)}` : d && !d.hasDocument ? 'Claude has not written its plan yet (document.json)' : '';
  const top = `<div class="ss-top">${tabs}<span class="grow"></span>${d && d.problems && d.problems.length ? `<span class="c-bad small">${icon('warning')} ${esc(d.problems[0])}</span>` : ''}
    <span class="muted small" title="${esc(d && d.scriptFile ? `The script: ${d.scriptFile}` : '')}">${esc(upd)}</span></div>`;
  let row = '';
  if (D.tab === 'script' && d) {
    const st = Object.keys(STATUS).map(k => { const c = sp.filter(s => s.status === k).length; return c ? `<span class="dleg st-${k}" title="${esc(STATUS[k])}: ${c}"><i></i>${esc(STATUS[k])} ${c}</span>` : ''; }).join('');
    row = `<div class="ss-filters">${FILT.filter(([k]) => k === 'all' || n(k)).map(([k, l]) => `<button class="chip${D.filter === k ? ' on' : ''}${k === 'requests' ? ' f-req' : ''}" data-dfilt="${k}">${k !== 'all' && k !== 'requests' ? icon(KIND[k].ic) : k === 'requests' ? icon('chat-circle-text') : ''}${esc(l)}<span class="cn">${n(k)}</span></button>`).join('')}
      <span class="grow"></span>${st}${S.query ? `<span class="muted small">${D.matches} match${D.matches === 1 ? '' : 'es'}</span>` : ''}</div>`;
  }
  const h = top + row;
  if (bar.dataset.h !== h) { bar.dataset.h = h; bar.innerHTML = h; }
}

// ---------------------------------------------------------------- the script, with its highlights and margin pictures
function marksOf() {
  const out = [];
  for (const s of spans()) if (s.placed) out.push({id: s.id, s: s.s16, e: s.e16, kind: s.kind, status: s.status, type: 'span', len: s.e16 - s.s16});
  for (const r of reqs()) if (r.placed) out.push({id: r.id, s: r.s16, e: r.e16, type: 'req', len: r.e16 - r.s16});
  if (D.pending) out.push({id: '_new', s: D.pending.s, e: D.pending.e, type: 'pending', len: D.pending.e - D.pending.s});
  return out;
}
const visible = m => m.type === 'pending' || (D.filter === 'all' ? true : D.filter === 'requests' ? m.type === 'req' : m.type === 'span' && m.kind === D.filter);
// the margin's picture: the first frame made, else the first reference (its clean copy when there is one: no captions)
function firstPic(s) {
  const f = (s.frames || []).find(x => x.thumb && !x.missing); if (f) return f.thumb;
  const r = (s.refs || []).find(x => x.thumb && !x.missing); return r ? (r.clean ? r.clean.thumb : r.thumb) : '';
}

function renderScript(keepScroll) {
  const box = $('#doc');
  const d = D.data;
  if (!d) return;
  if (!d.script) { box.innerHTML = `<div class="ss-note">${icon('info')} <div>This kit has no script yet.${d.statusNote ? ` ${esc(d.statusNote)}` : ''} <span class="muted">Put it in <b>brief\\script.txt</b> (or name it in document.json as script_file): it shows here, and the b-roll plan goes on top of it.</span></div></div>`; return; }
  const text = d.script;
  const marks = marksOf();
  const lines = [];
  let p = 0;
  for (const ln of text.split('\n')) { lines.push({s: p, e: p + ln.length, t: ln}); p += ln.length + 1; }
  const html = [];
  let para = 0;
  for (const L of lines) {
    if (!L.t.trim()) { html.push('<div class="dgap"></div>'); continue; }
    const on = marks.filter(m => m.s < L.e && m.e > L.s);
    const cuts = new Set([L.s, L.e]);
    for (const m of on) { cuts.add(Math.max(L.s, m.s)); cuts.add(Math.min(L.e, m.e)); }
    const pts = [...cuts].sort((a, b) => a - b);
    let inner = '';
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if (b <= a) continue;
      const seg = esc(text.slice(a, b));
      const cov = on.filter(m => m.s <= a && m.e >= b).sort((x, y) => x.len - y.len);
      if (!cov.length) { inner += `<span data-o="${a}">${seg}</span>`; continue; }
      const top = cov.find(m => m.type === 'pending') || cov.find(m => m.type === 'span') || cov[0];
      const hasReq = cov.some(m => m.type === 'req');
      const cls = ['dm', top.type === 'span' ? `k-${top.kind} st-${top.status}` : top.type === 'req' ? 'rqonly' : 'pend'];
      if (hasReq && top.type === 'span') cls.push('rq');
      if (!cov.some(visible)) cls.push('off');
      if (cov.some(m => m.id === D.cur)) cls.push('sel');
      if (cov.length > 1) cls.push('multi');
      if (cov.some(m => m.s === a && m.type === 'span')) cls.push('first');
      inner += `<mark class="${cls.join(' ')}" data-o="${a}" data-m="${cov.map(m => m.id).join(' ')}">${seg}</mark>`;
    }
    const head = HEAD_RE.test(L.t);
    const starts = on.filter(m => m.type !== 'pending' && m.s >= L.s && m.s < L.e).sort((x, y) => x.s - y.s);
    const margin = starts.map(m => {
      const x = byId(m.id); if (!x) return '';
      if (m.type === 'req') return `<button class="dth rq${m.id === D.cur ? ' sel' : ''}${visible(m) ? '' : ' off'}" data-span="${esc(m.id)}" title="Your b-roll request: ${esc(x.note || '')}"><span class="dth-pic none">${icon('chat-circle-text')}</span><span class="dth-id">${esc(m.id)}</span></button>`;
      const th = firstPic(x);
      return `<button class="dth st-${x.status}${m.id === D.cur ? ' sel' : ''}${visible(m) ? '' : ' off'}" data-span="${esc(m.id)}" title="${esc(`${x.id} · ${x.title || x.quote}`)}">${th ? `<img class="dth-pic" src="${esc(th)}" alt="" loading="lazy" decoding="async" draggable="false">` : `<span class="dth-pic none">${icon(KIND[x.kind].ic)}</span>`}<span class="dth-id"><i></i>${esc(x.id)}</span></button>`;
    }).join('');
    para++;
    html.push(`<div class="dpara${head ? ' dh' : ''}"><div class="dl" data-ls="${L.s}" data-le="${L.e}">${inner}</div><div class="dmargin">${margin}</div></div>`);
  }
  const unplaced = spans().filter(s => !s.placed);
  const tail = unplaced.length ? `<div class="dunplaced">${icon('warning', 'c-warn')} ${unplaced.length} of Claude's spans are not in the script any more (their words changed): ${unplaced.map(s => `<button class="rchip" data-span="${esc(s.id)}" title="${esc(s.quote)}">${esc(s.id)}</button>`).join(' ')}</div>` : '';
  const sc = UI.list ? UI.list.sc.scrollTop : 0;
  const extraNote = [d.sourceNote, d.statusNote].filter(Boolean).join(' · ');
  box.innerHTML = `<div class="dhead"><h2>${icon('note-pencil')}Our script</h2><p class="muted">${esc(d.scriptFile || '')}${extraNote ? ` · ${esc(extraNote)}` : ''} · select words to ask for a b-roll there · hover a highlight for thinking, click it for everything</p></div>
    <div class="dscript" id="dscript">${html.join('')}</div>${tail}`;
  if (keepScroll && UI.list) UI.list.sc.scrollTop = sc;
  applySearch();
}

// ---------------------------------------------------------------- the Instructions sub-tab
function renderInstr() {
  const d = D.data;
  const text = d ? d.instructions.text : '';
  $('#doc').innerHTML = `<div class="dinstr"><div class="dhead"><h2>${icon('sparkle-fill')}Instructions for Claude</h2><p class="muted">Kept in claude_instructions.md in the kit folder; Claude reads it before every new generation. The same text as the box on top of the other tabs.</p></div>
    <div class="dinstr-state muted small" id="dinstr-state">${esc(D.instrState || (d && d.instructions.at ? `Saved ${new Date(d.instructions.at * 1000).toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'})}` : ''))}</div>
    <textarea id="dinstr-ta" spellcheck="true" placeholder="For example: every dog b-roll is a golden Lab; no captions in any frame; hooks stay weird.">${esc(text)}</textarea></div>`;
  const ta = $('#dinstr-ta');
  ta.addEventListener('input', () => { D.instrDirty = true; D.instrState = 'Saving…'; $('#dinstr-state').textContent = D.instrState; clearTimeout(D.instrTimer); D.instrTimer = setTimeout(saveInstr, 700); });
}
async function saveInstr() {
  const ta = $('#dinstr-ta'); if (!ta) return;
  const text = ta.value;
  try {
    const r = await api(A('instructions'), {method: 'POST', body: {text}});
    D.instrDirty = false; D.instrState = '';
    if (D.data) D.data.instructions = {text, at: r.at};
    if (UI.notes && UI.notes.syncInstr) UI.notes.syncInstr(text, r.at);
    const st = $('#dinstr-state'); if (st) st.textContent = `Saved ${new Date(r.at * 1000).toLocaleTimeString()}`;
  } catch (e) { D.instrState = 'Not saved: ' + e.message; const st = $('#dinstr-state'); if (st) st.textContent = D.instrState; }
}

// ---------------------------------------------------------------- the viewer column: one span, one request, or the overview
// a reference with a clean copy (captions removed on Flow: clean_path / clean_media) shows both, the clean one second
function picsHtml(list, what) {
  if (!list.length) return '';
  const img = (p, key, cap) => `<span class="di-img" data-dpic="${key}" title="${esc(cap)} · click to enlarge"><img src="${esc(p.thumb || p.src)}" alt="" decoding="async" loading="lazy"><i>${esc(cap)}</i></span>`;
  return `<div class="di-pics">${list.map((p, i) => `<figure class="di-pic${p.missing ? ' missing' : ''}${p.clean ? ' two' : ''}" title="${p.missing ? 'This picture is not on disk' : ''}">
    ${p.missing ? `<span class="di-miss">${icon('warning')}</span>` : p.clean ? `${img(p, `${what}:${i}`, 'Reference')}${img(p.clean, `${what}:${i}:c`, 'Clean copy')}` : img(p, `${what}:${i}`, '').replace('<i></i>', '')}
    <figcaption><b>${esc(p.id || (p.kind === 'media' ? (p.media || '').slice(0, 8) : ''))}</b>${esc((p.label || '').replace(new RegExp(`^${(p.id || '').replace(/[^\w]/g, '')}\\s*[·:-]?\\s*`), ''))}${p.path ? `<span class="muted small">${esc(p.path)}</span>` : ''}</figcaption></figure>`).join('')}</div>`;
}
// every picture of a span for the large viewer, in the order the column shows them (a ref's clean copy after it)
function flatPics(x) {
  const out = [];
  for (const what of ['refs', 'frames']) (x[what] || []).forEach((p, i) => {
    if (p.missing) return;
    out.push({key: `${what}:${i}`, src: p.src, title: `${x.id} · ${p.id || ''}${what === 'frames' ? ' · made' : ''}`, sub: p.label || p.path || ''});
    if (p.clean) out.push({key: `${what}:${i}:c`, src: p.clean.src, title: `${x.id} · ${p.id || ''} · clean copy`, sub: 'The same reference with its captions removed on Flow'});
  });
  return out;
}
function renderInsp() {
  const box = $('#dinsp');
  if (!box || !isOn()) return;
  const d = D.data;
  if (!d) { box.innerHTML = ''; return; }
  const x = D.cur ? byId(D.cur) : null;
  if (!x) { box.innerHTML = overview(); return; }
  const nav = `<span class="grow"></span><button class="ibtn" data-dnav="-1" title="Previous (↑)">${icon('caret-left')}</button><button class="ibtn" data-dnav="1" title="Next (↓)">${icon('caret-right')}</button><button class="ibtn" data-dclose title="Back to the overview (Esc)">${icon('x')}</button>`;
  if (isReq(x)) {
    const sp = x.span ? byId(x.span) : null;
    box.innerHTML = `<div class="di"><div class="di-top">${icon('chat-circle-text', 'c-warn')}<b>${esc(x.id)}</b><span class="pill ${x.status === 'new' ? 'p-review' : 'p-approved'}">${x.status === 'new' ? 'Waiting for Claude' : 'Done'}</span>${nav}</div>
      <h2 class="di-title">Your b-roll request</h2>
      ${x.placed ? `<blockquote class="di-quote">“${esc(x.quote)}”</blockquote>` : `<p class="c-warn small">${icon('warning')} These words are not in the script any more: “${esc(x.quote)}”</p>`}
      <section><h3>What the b-roll should show</h3><textarea id="dreq-note" rows="5">${esc(x.note || '')}</textarea>
        <div class="nrow"><button class="btn primary sm" data-dreq="save">Save the change <kbd>Ctrl+Enter</kbd></button><button class="btn sm" data-dreq="withdraw" title="Claude skips it; it stays in the file as withdrawn">Withdraw it</button><span class="muted small">${esc(new Date(x.at).toLocaleString())}</span></div></section>
      ${x.answer ? `<section><h3>Claude</h3><p>${esc(x.answer)}</p></section>` : ''}
      ${sp ? `<p>Claude made it into <button class="rchip" data-span="${esc(sp.id)}">${esc(sp.id)}</button> ${esc(sp.title || '')}</p>` : ''}
      <p class="muted small">Saved in requests\\broll_requests.json. Claude reads the new ones, plans the b-roll and marks them done.</p></div>`;
    return;
  }
  const others = (x.placed ? [...spans().filter(s => s.placed && s.id !== x.id && s.s16 < x.e16 && s.e16 > x.s16), ...reqs().filter(r => r.placed && r.s16 < x.e16 && r.e16 > x.s16)] : []);
  const k = KIND[x.kind] || KIND.broll;
  box.innerHTML = `<div class="di"><div class="di-top">${icon(k.ic)}<b>${esc(x.id)}</b><span class="tag2">${esc(k.label)}</span><span class="dstat st-${x.status}"><i></i>${esc(STATUS[x.status] || x.statusRaw)}</span>${nav}</div>
    ${x.title ? `<h2 class="di-title">${esc(x.title)}</h2>` : ''}
    ${x.placed ? `<blockquote class="di-quote">“${esc(x.quote)}”</blockquote>` : `<p class="c-warn small">${icon('warning')} Not in the script any more: “${esc(x.quote)}”</p>`}
    <section><h3>${icon('sparkle', 'c-warn')}Claude's thinking</h3>${x.thinkingHtml ? `<div class="md">${x.thinkingHtml}</div>` : '<p class="muted">No thinking written for this one yet.</p>'}</section>
    <section><h3>${icon('images')}Reference frames <span class="muted">· ${x.refs.length}</span></h3>${picsHtml(x.refs, 'refs') || '<p class="muted small">None picked for this one.</p>'}</section>
    <section><h3>${icon('image')}Frames made <span class="muted">· ${x.frames.length}</span></h3>${picsHtml(x.frames, 'frames') || '<p class="muted small">Nothing generated yet: they show here as soon as Claude adds them.</p>'}</section>
    ${others.length ? `<section><h3>Also on these words</h3><p>${others.map(o => `<button class="rchip${isReq(o) ? ' hk' : ''}" data-span="${esc(o.id)}">${esc(o.id)}</button>`).join(' ')}</p></section>` : ''}
    ${x.section || x.scene ? `<p class="muted small">${x.section ? esc(x.section) : ''}${x.scene ? ` · reference scene ${esc(x.scene)}` : ''}</p>` : ''}</div>`;
}
function overview() {
  const d = D.data;
  const sp = spans(), rq = reqs();
  const byKind = Object.keys(KIND).map(k => [k, sp.filter(s => s.kind === k).length]).filter(([, n]) => n);
  const bySt = Object.keys(STATUS).map(k => [k, sp.filter(s => s.status === k).length]).filter(([, n]) => n);
  return `<div class="di"><div class="di-top">${icon('note-pencil')}<b>The document</b></div>
    <h2 class="di-title">${sp.length} spans on the script${rq.length ? `, ${rq.length} request${rq.length === 1 ? '' : 's'} of yours waiting` : ''}</h2>
    <p class="muted small">${esc(d.scriptFile || 'no script')}${d.updated ? ` · Claude updated it ${esc(ago(Date.parse(d.updated) / 1000))}` : ''}</p>
    ${sp.length ? `<table class="tbl"><tbody>${byKind.map(([k, n]) => `<tr><td>${icon(KIND[k].ic)} ${esc(KIND[k].label)}</td><td class="n">${n}</td></tr>`).join('')}</tbody></table>
      <table class="tbl"><tbody>${bySt.map(([k, n]) => `<tr><td><span class="dstat st-${k}"><i></i>${esc(STATUS[k])}</span></td><td class="n">${n}</td></tr>`).join('')}</tbody></table>` : '<p class="muted">Claude has not put its b-roll plan on the script yet. It writes document.json in the kit folder; the highlights show here by themselves.</p>'}
    <section><h3>${icon('chat-circle-text', 'c-warn')}Your requests waiting for Claude <span class="muted">· ${rq.length}</span></h3>
      ${rq.length ? rq.map(r => `<button class="di-req" data-span="${esc(r.id)}"><b>${esc(r.id)}</b><span>“${esc(r.quote)}”</span><span class="muted">${esc(r.note || '')}</span></button>`).join('') : '<p class="muted small">None. Select words in the script, then “B-roll here”, and write what it should show.</p>'}</section>
    <section><h3>Keys</h3><p class="muted small">↑ ↓ the highlights in order · B a b-roll on the selected words · Enter its pictures · Esc back here · 1 Script · 2 Instructions · / search</p></section></div>`;
}

// ---------------------------------------------------------------- choosing a highlight
function select(id, opts = {}) {
  D.cur = id;
  for (const el of document.querySelectorAll('#dscript .sel')) el.classList.remove('sel');
  if (id) for (const el of document.querySelectorAll(`#dscript [data-m~="${CSS.escape(id)}"], #dscript [data-span="${CSS.escape(id)}"]`)) el.classList.add('sel');
  renderInsp();
  if (id && opts.reveal) reveal(id, opts.instant);
  UI.hash();
}
function reveal(id, instant) {
  const el = document.querySelector(`#dscript [data-m~="${CSS.escape(id)}"]`) || document.querySelector(`#dscript [data-span="${CSS.escape(id)}"]`);
  if (!el || !UI.list) return;
  const sc = UI.list.sc, r = el.getBoundingClientRect(), sr = sc.getBoundingClientRect();
  if (r.top < sr.top + 60 || r.bottom > sr.bottom - 40) sc.scrollTo({top: sc.scrollTop + r.top - sr.top - sr.height / 3, behavior: instant ? 'auto' : 'smooth'});
}
function order() {
  const ms = marksOf().filter(m => m.type !== 'pending' && visible(m)).sort((a, b) => a.s - b.s || a.len - b.len);
  return [...ms.map(m => m.id), ...spans().filter(s => !s.placed).map(s => s.id)];
}
function step(dir) {
  const ids = order(); if (!ids.length) return;
  let i = ids.indexOf(D.cur);
  i = i < 0 ? (dir > 0 ? 0 : ids.length - 1) : i + dir;
  if (i < 0 || i >= ids.length) { UI.toast(dir > 0 ? 'That was the last one.' : 'That was the first one.'); return; }
  select(ids[i], {reveal: true});
}

// ---------------------------------------------------------------- the hover card
function card() { let c = $('#dpop'); if (!c) { c = document.createElement('div'); c.id = 'dpop'; c.className = 'dpop'; c.hidden = true; document.body.appendChild(c); } return c; }
function showCard(id, el) {
  const x = byId(id); if (!x) return;
  const c = card();
  if (isReq(x)) c.innerHTML = `<div class="dp-top">${icon('chat-circle-text', 'c-warn')}<b>${esc(x.id)}</b><span class="muted">Your b-roll request · ${x.status === 'new' ? 'waiting for Claude' : 'done'}</span></div><p>${esc(x.note || '')}</p>`;
  else {
    const pics = [...(x.frames || []), ...(x.refs || []).map(p => p.clean && !p.missing ? {...p, thumb: p.clean.thumb} : p)].filter(p => p.thumb && !p.missing).slice(0, 4);
    const k = KIND[x.kind] || KIND.broll;
    c.innerHTML = `<div class="dp-top">${icon(k.ic)}<b>${esc(x.id)}</b><span class="dstat st-${x.status}"><i></i>${esc(STATUS[x.status] || x.statusRaw)}</span><span class="muted">${esc(k.label)}</span></div>
      ${x.title ? `<p class="dp-title">${esc(x.title)}</p>` : ''}${x.thinkingHtml ? `<div class="md dp-md">${x.thinkingHtml}</div>` : ''}
      ${pics.length ? `<div class="dp-pics">${pics.map(p => `<img src="${esc(p.thumb)}" alt="" decoding="async">`).join('')}</div>` : ''}<p class="dp-more muted small">Click for everything (${x.refs.length} ref${x.refs.length === 1 ? '' : 's'}, ${x.frames.length} frame${x.frames.length === 1 ? '' : 's'})</p>`;
  }
  c.hidden = false;
  const r = el.getBoundingClientRect(), w = c.offsetWidth, h = c.offsetHeight;
  let left = Math.min(Math.max(8, r.left), innerWidth - w - 8);
  let top = r.bottom + 8;
  if (top + h > innerHeight - 8) top = Math.max(8, r.top - h - 8);
  c.style.left = `${left}px`; c.style.top = `${top}px`;
}
function hideCard() { clearTimeout(D.hoverTimer); const c = $('#dpop'); if (c) c.hidden = true; for (const el of document.querySelectorAll('#dscript .hl')) el.classList.remove('hl'); }
function onOver(e) {
  const t = e.target.closest && (e.target.closest('mark.dm[data-m]') || e.target.closest('[data-span]'));
  if (!t || !$('#doc').contains(t) || D.composing) return;
  const id = t.dataset.span || t.dataset.m.split(' ')[0];
  if (id === '_new') return;
  clearTimeout(D.hideTimer); clearTimeout(D.hoverTimer);
  for (const el of document.querySelectorAll('#dscript .hl')) el.classList.remove('hl');
  for (const el of document.querySelectorAll(`#dscript [data-m~="${CSS.escape(id)}"], #dscript [data-span="${CSS.escape(id)}"]`)) el.classList.add('hl');
  D.hoverTimer = setTimeout(() => showCard(id, t), 140);
}
function onOut(e) {
  const t = e.target.closest && (e.target.closest('mark.dm[data-m]') || e.target.closest('[data-span]'));
  if (!t || (e.relatedTarget && t.contains(e.relatedTarget))) return;
  clearTimeout(D.hoverTimer);
  D.hideTimer = setTimeout(hideCard, 80);
}

// ---------------------------------------------------------------- selecting words -> a b-roll request
function textPos(container, offset, root) {
  if (container.nodeType === 3) { const seg = container.parentElement && container.parentElement.closest('[data-o]'); return seg && root.contains(seg) ? Number(seg.dataset.o) + offset : null; }
  if (container.dataset && container.dataset.o !== undefined) return Number(container.dataset.o) + (offset ? container.textContent.length : 0);
  // a boundary between elements: the first script text after it (the margins' labels are skipped), else the end
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const target = container.childNodes[offset];
  if (target) {
    w.currentNode = target;
    let n = target.nodeType === 3 ? target : w.nextNode();
    while (n && !n.parentElement.closest('[data-o]')) n = w.nextNode();
    if (n) return Number(n.parentElement.closest('[data-o]').dataset.o);
  }
  const line = container.closest ? container.closest('.dl') : null;
  return line ? Number(line.dataset.le) : D.data.script.length;
}
function selection() {
  const root = $('#dscript'); const sel = getSelection();
  if (!root || !sel || sel.isCollapsed || !sel.rangeCount) return null;
  const r = sel.getRangeAt(0);
  if (!root.contains(r.commonAncestorContainer) && r.commonAncestorContainer !== root) return null;
  let s = textPos(r.startContainer, r.startOffset, root), e = textPos(r.endContainer, r.endOffset, root);
  if (s === null || e === null) return null;
  if (e < s) [s, e] = [e, s];
  const text = D.data.script;
  while (s < e && /\s/.test(text[s])) s++;
  while (e > s && /\s/.test(text[e - 1])) e--;
  if (e - s < 2) return null;
  return {s, e, quote: text.slice(s, e), rect: r.getBoundingClientRect()};
}
function addBtn() { let b = $('#dadd'); if (!b) { b = document.createElement('button'); b.id = 'dadd'; b.className = 'btn sm dadd'; b.hidden = true; b.innerHTML = `${icon('film-strip')}B-roll here <kbd>B</kbd>`; b.addEventListener('mousedown', e => e.preventDefault()); b.addEventListener('click', () => openCompose()); document.body.appendChild(b); } return b; }
function hideAdd() { const b = $('#dadd'); if (b) b.hidden = true; }
function onMouseUp() {
  if (D.composing || D.tab !== 'script') return;
  setTimeout(() => {
    const s = selection();
    const b = addBtn();
    if (!s) { b.hidden = true; return; }
    D.sel = s;
    b.hidden = false;
    const w = b.offsetWidth;
    b.style.left = `${Math.min(innerWidth - w - 8, Math.max(8, s.rect.right - w))}px`;
    b.style.top = `${Math.max(8, s.rect.top - 38)}px`;
  }, 0);
}
function openCompose() {
  const s = selection();
  if (!s) { UI.toast('Select the words first: the b-roll goes over them.', 'warn'); return; }
  hideAdd(); hideCard();
  D.sel = s; D.pending = {s: s.s, e: s.e}; D.composing = true;
  renderScript(true);
  getSelection().removeAllRanges();
  let c = $('#dcompose');
  if (!c) { c = document.createElement('div'); c.id = 'dcompose'; c.className = 'dcompose'; document.body.appendChild(c); }
  c.innerHTML = `<div class="dc-top">${icon('film-strip')}<b>A b-roll here</b><span class="grow"></span><button class="ibtn" data-dc="cancel" title="Cancel (Esc)">${icon('x')}</button></div>
    <blockquote class="di-quote">“${esc(s.quote.length > 220 ? s.quote.slice(0, 220) + '…' : s.quote)}”</blockquote>
    <textarea id="dc-note" rows="4" placeholder="What should the b-roll show? For example: Poppy asleep on the couch, the camera low, morning light."></textarea>
    <div class="nrow"><button class="btn primary sm" data-dc="save">Save for Claude <kbd>Ctrl+Enter</kbd></button><button class="btn sm" data-dc="cancel">Cancel <kbd>Esc</kbd></button><span class="muted small">Goes to requests\\broll_requests.json</span></div>`;
  c.hidden = false;
  const r = (document.querySelector('#dscript mark.pend') || {getBoundingClientRect: () => s.rect}).getBoundingClientRect();
  const w = Math.min(460, innerWidth - 16);
  c.style.width = `${w}px`;
  c.style.left = `${Math.min(innerWidth - w - 8, Math.max(8, r.left))}px`;
  const h = c.offsetHeight;
  c.style.top = `${r.bottom + 10 + h > innerHeight ? Math.max(8, r.top - h - 10) : r.bottom + 10}px`;
  c.onclick = e => { const b = e.target.closest('[data-dc]'); if (b) { if (b.dataset.dc === 'save') saveCompose(); else closeCompose(true); } };
  const ta = $('#dc-note');
  ta.addEventListener('keydown', e => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeCompose(true); }
    else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); saveCompose(); }
  });
  ta.focus();
}
function closeCompose(rerender) {
  const c = $('#dcompose'); if (c) c.hidden = true;
  const was = D.composing;
  D.composing = false; D.pending = null;
  if (was && rerender && isOn() && D.tab === 'script') renderScript(true);
}
async function saveCompose() {
  const note = ($('#dc-note') || {}).value || '';
  if (!note.trim()) { UI.toast('Write what the b-roll should show.', 'warn'); $('#dc-note').focus(); return; }
  const s = D.sel;
  try {
    const r = await api(A('document/requests'), {method: 'POST', body: {action: 'add', s16: s.s, e16: s.e, quote: s.quote, note}});
    closeCompose(false);
    UI.toast(`Saved for Claude: ${r.request.id} (requests\\broll_requests.json)`, 'ok');
    D.cur = r.request.id;
    await refresh();
  } catch (e) { UI.toast('Not saved: ' + e.message, 'bad'); }
}
async function refresh() {
  try { D.data = await api(A('document')); } catch (e) { /* the poll tries again */ }
  if (isOn()) { renderAll(); UI.renderChrome(); UI.hash(); }
}
async function reqAction(kind) {
  const x = byId(D.cur); if (!x || !isReq(x)) return;
  try {
    if (kind === 'save') { await api(A('document/requests'), {method: 'POST', body: {action: 'note', id: x.id, note: $('#dreq-note').value}}); UI.toast(`${x.id} changed: Claude reads it again`, 'ok'); }
    else { await api(A('document/requests'), {method: 'POST', body: {action: 'withdraw', id: x.id}}); UI.toast(`${x.id} withdrawn: Claude skips it`, 'ok'); D.cur = null; }
    await refresh();
  } catch (e) { UI.toast('Not saved: ' + e.message, 'bad'); }
}

// ---------------------------------------------------------------- search: the words found light up (CSS highlights)
function applySearch() {
  D.matches = 0;
  if (!(window.CSS && CSS.highlights && window.Highlight)) return;
  CSS.highlights.delete('docq');
  const q = S.query.trim().toLowerCase();
  const root = $('#dscript');
  if (!q || !root || D.tab !== 'script') { renderBar(); return; }
  const ranges = [];
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let n, first = null;
  while ((n = w.nextNode())) {
    const t = n.data.toLowerCase();
    let i = t.indexOf(q);
    while (i >= 0) { const r = new Range(); r.setStart(n, i); r.setEnd(n, i + q.length); ranges.push(r); if (!first) first = n.parentElement; i = t.indexOf(q, i + q.length); }
  }
  D.matches = ranges.length;
  if (ranges.length) CSS.highlights.set('docq', new Highlight(...ranges));
  if (first && UI.list) { const sc = UI.list.sc, r = first.getBoundingClientRect(), sr = sc.getBoundingClientRect(); if (r.top < sr.top || r.bottom > sr.bottom) sc.scrollTo({top: sc.scrollTop + r.top - sr.top - sr.height / 3}); }
  renderBar();
}
export function onQuery() { if (isOn() && D.tab === 'script') applySearch(); }

// ---------------------------------------------------------------- mouse and keys
function onClick(e) {
  const tb = e.target.closest('[data-dtab]'); if (tb) { setTab(tb.dataset.dtab); return; }
  const f = e.target.closest('[data-dfilt]'); if (f) { D.filter = f.dataset.dfilt; renderBar(); renderScript(true); return; }
  const pic = e.target.closest('[data-dpic]');
  if (pic) { const x = byId(D.cur); if (!x) return; const list = flatPics(x); const k = list.findIndex(p => p.key === pic.dataset.dpic); if (k >= 0) VW.open(list, k); return; }
  const nv = e.target.closest('[data-dnav]'); if (nv) { step(Number(nv.dataset.dnav)); return; }
  if (e.target.closest('[data-dclose]')) { select(null); return; }
  const rq = e.target.closest('[data-dreq]'); if (rq) { reqAction(rq.dataset.dreq); return; }
  const sp = e.target.closest('[data-span]'); if (sp) { select(sp.dataset.span, {reveal: !$('#doc').contains(sp) || !!sp.closest('.dunplaced')}); return; }
  const m = e.target.closest('mark.dm[data-m]');
  if (m && !(getSelection() && !getSelection().isCollapsed)) {
    const ids = m.dataset.m.split(' ').filter(x => x !== '_new');
    if (!ids.length) return;
    const i = ids.indexOf(D.cur);
    select(i >= 0 && ids.length > 1 ? ids[(i + 1) % ids.length] : ids[0]);       // a second click on stacked highlights: the next one
  }
}
export function onKey(e, c) {
  if (VW.isOpen()) return VW.onKey(c);
  if (!isOn()) return false;
  switch (c) {
    case 'ArrowDown': case 'n': if (D.tab === 'script') step(1); return D.tab === 'script';
    case 'ArrowUp': case 'Shift+n': if (D.tab === 'script') step(-1); return D.tab === 'script';
    case 'b': if (D.tab === 'script') openCompose(); return true;
    case '1': setTab('script'); return true;
    case '2': setTab('instructions'); return true;
    case 'Enter': { const x = byId(D.cur); if (x && !isReq(x)) { const list = flatPics(x); if (list.length) VW.open(list, 0); } return true; }
    case 'Escape': {
      if (D.composing) { closeCompose(true); return true; }
      const b = $('#dadd');
      if (b && !b.hidden) { hideAdd(); getSelection().removeAllRanges(); return true; }
      if (D.cur) { select(null); return true; }
      return false;
    }
    case '/': { const q = $('#q'); if (q) { q.focus(); q.select(); } return true; }
    default: return false;
  }
}

// ---------------------------------------------------------------- boot
export function init() {
  const doc = $('#doc'), ins = document.createElement('div');
  ins.id = 'dinsp'; ins.className = 'dinsp'; ins.hidden = true;
  $('#insp').appendChild(ins);
  doc.addEventListener('click', onClick);
  doc.addEventListener('mouseover', onOver);
  doc.addEventListener('mouseout', onOut);
  doc.addEventListener('mouseup', onMouseUp);
  ins.addEventListener('click', onClick);
  ins.addEventListener('keydown', e => { if (e.target.id === 'dreq-note' && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); reqAction('save'); } });
  $('#docbar').addEventListener('click', onClick);
  document.addEventListener('selectionchange', () => { if (isOn() && !D.composing) { const s = getSelection(); if (!s || s.isCollapsed) hideAdd(); } });
  $('#scroller').addEventListener('scroll', () => { if (isOn()) { hideCard(); hideAdd(); } }, {passive: true});
}
