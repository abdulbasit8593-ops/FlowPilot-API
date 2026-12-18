// The Audio track (2026-10-28): the avatar's spoken lines with the user's switches. On every card: the clip length (click:
// the next length the model makes: Omni 1.2 3 -> 4 -> ... -> 15 s since 2026-12-11; Veo 4, 6 and 8), the words she says, and
// the lead-in words (click: the next lead-in of the Settings list). On top: the model of every line (Omni 1.2 or Veo 3.1).
// The choices go to <kit>/line_overrides.json
// through POST /api/kits/<slug>/lines/override; kit.py stays as Claude wrote it and the server uses the overrides for
// every later take.
import {S, UI, item, section} from './store.js';
import {api, esc, icon} from './util.js';

const post = (url, body) => api(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const busy = new Set();
const OMNI_SECONDS = Array.from({length: 13}, (_, i) => i + 3);   // Omni 1.2: 3 to 15 s (the server sends secondsAllowed)

const fmt = (n, d = 1) => (n === null || n === undefined ? '?' : Number(n).toFixed(d).replace(/\.0$/, ''));
const lineSection = () => S.sections.find(s => s.id === 'lines') || null;

// the words she says, counted the way the server counts them (app/mcp/ugc.py WORD_RE): the lead-in is spoken too
// (the user, 2026-10-28), so every number counts it and changes the moment the lead-in or the length changes
const WORD_RE = /[A-Za-z0-9']+/g;
export const countWords = s => (String(s || '').match(WORD_RE) || []).length;
export function spoken(it) {
  const lead = countWords(it.lead), line = countWords(it.words);
  const secs = Number(it.seconds) || 0;
  return {lead, line, total: lead + line, wps: secs ? (lead + line) / secs : null};
}

// ---------------------------------------------------------------- the card's controls (card.js puts them in the header)
export function cardControls(it) {
  if (it.section !== 'lines' || it.seconds === undefined) return '';
  const allowed = it.secondsAllowed || OMNI_SECONDS;
  const bad = it.secondsOk === false;
  const was = it.snappedFrom ? ` (was ${it.snappedFrom} s: Veo makes ${allowed.join(', ')} s)` : '';
  const secTitle = bad ? `${it.seconds} s is not a length ${it.modelKey === 'veo' ? 'Veo 3.1' : 'this model'} makes: click to pick ${allowed.join(', ')} s`
    : `This line's clip is ${it.seconds} s${was}. Click: ${allowed.join(' → ')} s${it.kitSeconds && Number(it.kitSeconds) !== Number(it.seconds) ? ` (kit.py says ${it.kitSeconds} s)` : ''}`;
  const w = spoken(it);
  const pace = `${fmt(w.wps)} words/s · ${fmt(it.pace, 2)} syl/s`;
  const band = (lineSection() || {}).paceBand || [3.3, 4.4];
  return `<button class="secs${bad ? ' bad' : ''}${it.snappedFrom ? ' snapped' : ''}" data-secs="${esc(it.key)}" title="${esc(secTitle)}">${icon('hourglass-medium')}${esc(String(it.seconds))} s</button>`
    + `<span class="wc" title="Every word she says in this clip: the lead-in and the line"><b>${w.total}</b> words <span class="wcs">(${w.lead} lead-in + ${w.line})</span></span>`
    + `<span class="lpace${it.paceOff ? ' off' : ''}" title="Words a second = every word she says (lead-in + line) / the clip's ${esc(String(it.seconds))} s. Syllables a second, the lead-in included, fill the clip; aim ${band[0]}-${band[1]}.">${esc(pace)}</span>`
    + (it.changed ? `<span class="lchg" title="Changed on this page (kit.py: ${esc(String(it.kitSeconds ?? '?'))} s, “${esc(it.kitLead || 'no lead-in')}”). New takes use it.">changed</span>` : '');
}

// the lead-in words, clickable (card.js wordsHtml)
export function leadHtml(it) {
  const leads = (lineSection() || {}).leads || [];
  const t = it.lead || '';
  return `<span class="lead lead-btn" data-lead="${esc(it.key)}" role="button" tabindex="-1" title="Lead-in: click for the next one (${esc(leads.join(' · '))}). The list is in Settings (?).">${esc(t || '+ lead-in')}</span>`;
}

// ---------------------------------------------------------------- the model switch on top of the Audio track
export function modelBar(sec) {
  if (!sec || sec.id !== 'lines' || !sec.models) return '';
  const n = sec.items.length;
  let secs = 0, words = 0;                       // from the cards, so a click on a line updates the totals at once
  for (const k of sec.items) { const it = item(k); if (it) { secs += Number(it.seconds) || 0; words += spoken(it).total; } }
  return `<div class="lmodel" role="group" aria-label="Model for every line"><span class="lml">Model</span>
    ${sec.models.map(m => `<button class="seg${sec.lineModel === m.key ? ' on' : ''}" data-lmodel="${esc(m.key)}" aria-pressed="${sec.lineModel === m.key}" title="Every line on ${esc(m.flow)} in Google Flow">${esc(m.label)}</button>`).join('')}
    <span class="lsum" title="Every word she says, the lead-ins included">${n} lines · ${secs} s of clips · <b>${words.toLocaleString()}</b> words</span></div>`;
}

// ---------------------------------------------------------------- the switches
function apply(key, ln) {
  const it = item(key);
  if (!it || !ln) return;
  Object.assign(it, {seconds: ln.seconds, lead: ln.lead, secondsOk: ln.secondsOk, secondsAllowed: ln.secondsAllowed, wordCount: ln.wordCount,
                     wps: ln.wps, pace: ln.pace, changed: ln.changed, snappedFrom: ln.snappedFrom, model: ln.model, modelKey: ln.modelKey});
  const band = (lineSection() || {}).paceBand || [3.3, 4.4];
  it.paceOff = ln.pace === null || ln.pace > band[1] || ln.pace < band[0];
}

async function send(key, body, optimistic) {
  const it = item(key);
  if (!it || busy.has(key)) return;
  busy.add(key);
  const before = {seconds: it.seconds, lead: it.lead};
  Object.assign(it, optimistic);
  UI.refresh([key]);
  if (UI.renderAbove) UI.renderAbove();
  try {
    const d = await post(`/api/kits/${encodeURIComponent(S.slug)}/lines/override`, {id: it.id, ...body});
    apply(key, d.line);
  } catch (err) {
    Object.assign(it, before);
    UI.toast(err.message || 'Could not save the change', 'bad');
  } finally {
    busy.delete(key);
    UI.refresh([key]);
    if (UI.renderAbove) UI.renderAbove();
  }
}

export function cycleSeconds(key) {
  const it = item(key);
  if (!it) return;
  const allowed = it.secondsAllowed || OMNI_SECONDS;
  const i = allowed.indexOf(Number(it.seconds));
  const next = allowed[(i + 1) % allowed.length];       // a length the model does not make goes to the first one
  send(key, {seconds: next}, {seconds: next, secondsOk: true, snappedFrom: null});
}

export function cycleLead(key) {
  const it = item(key);
  const leads = (lineSection() || {}).leads || [];
  if (!it || !leads.length) return;
  const i = leads.indexOf(it.lead || '');
  const next = leads[(i + 1) % leads.length];
  send(key, {lead: next}, {lead: next});
}

export async function setModel(key) {
  const sec = lineSection();
  if (!sec || sec.lineModel === key) return;
  const was = sec.lineModel;
  sec.lineModel = key;
  UI.renderAbove();
  try {
    const d = await post(`/api/kits/${encodeURIComponent(S.slug)}/lines/override`, {model: key});
    for (const ln of d.lines || []) apply(`lines/${ln.id}`, ln);
    sec.totalSeconds = (d.lines || []).reduce((a, ln) => a + (Number(ln.seconds) || 0), 0);
    UI.refresh((d.lines || []).map(ln => `lines/${ln.id}`));
    UI.renderAbove();
    const label = key === 'veo' ? 'Veo 3.1' : 'Omni 1.2';
    const extra = (d.snapped || []).length ? ` ${d.snapped.length} line${d.snapped.length === 1 ? '' : 's'} over 8 s set to 8 s (Veo makes 4, 6 and 8 s).`
      : (d.restored || []).length ? ` ${d.restored.length} line${d.restored.length === 1 ? '' : 's'} back to ${d.restored.length === 1 ? 'its' : 'their'} own length.` : '';
    UI.toast(`Every line on ${label}.${extra}`, 'ok');
  } catch (err) {
    sec.lineModel = was;
    UI.renderAbove();
    UI.toast(err.message || 'Could not change the model', 'bad');
  }
}

// ---------------------------------------------------------------- Settings: the lead-in list (the "?" sheet)
export async function leadsSettingsHtml() {
  let rows = [];
  try { rows = (await api('/api/kit-settings/lead-ins')).leads || []; } catch (e) { /* the sheet still opens */ }
  return `<div class="sh-leads"><h3>${icon('microphone')}Lead-ins on the Audio track</h3>
    <p class="muted small">One per line, in the order a click on a line's lead-in goes through them. The take check finds where the line starts from the words, whatever the lead-in.</p>
    <textarea id="leads-ta" rows="${Math.max(4, rows.length + 1)}" spellcheck="false">${esc(rows.map(r => r.text).join('\n'))}</textarea>
    <p class="muted small" id="leads-counts">${leadCounts(rows.map(r => r.text))}</p>
    <div class="nrow"><button class="btn primary sm" data-save-leads>Save the lead-ins</button><span class="muted small" id="leads-msg"></span></div></div>`;
}

function leadCounts(list) {
  return list.filter(Boolean).map(t => `${esc(t)} <b>${countWords(t)}</b>`).join(' · ') + (list.length ? ' words: every word is spoken and counted on the cards.' : '');
}
document.addEventListener('input', e => {
  if (e.target && e.target.id === 'leads-ta') {
    const el = document.getElementById('leads-counts');
    if (el) el.innerHTML = leadCounts(e.target.value.split('\n').map(s => s.trim()));
  }
});

export async function saveLeads() {
  const ta = document.getElementById('leads-ta');
  if (!ta) return;
  const leads = ta.value.split('\n').map(s => s.trim()).filter(Boolean);
  const msg = document.getElementById('leads-msg');
  try {
    const d = await post('/api/kit-settings/lead-ins', {leads});
    const sec = lineSection();
    if (sec) sec.leads = (d.leads || []).map(r => r.text);
    if (msg) msg.textContent = `Saved: ${(d.leads || []).length} lead-ins.`;
    UI.toast('Lead-ins saved', 'ok');
  } catch (err) {
    if (msg) msg.textContent = err.message || 'Not saved';
  }
}

export const isAudio = () => { const s = section(); return !!(s && s.id === 'lines'); };
