// What one row of the list looks like (design revision 3): a group header with its status strip, an item card (one card
// per row: the header with the actions; on the left the words, the description and the prompt in use; on the right one
// thin box for the pictures and one for the videos), or the end card.
// Pure functions of the store: the list calls them when a row mounts or its item changes.
import {S, item, matches, takeId} from './store.js';
import {esc, icon, promptHtml} from './util.js';
import {keyHint} from './keymap.js';
import * as UP4 from './up4k.js';
import {cardControls, leadHtml} from './audio.js';

export const thumbUrl = t => t.mid ? `/api/kits/${encodeURIComponent(S.slug)}/thumb/${t.mid}.webp?v=${S.thumbV}`
  : t.file && t.file.startsWith('frame:') ? `/api/kits/${encodeURIComponent(S.slug)}/thumbf/frame/${encodeURIComponent(t.file.slice(6))}` : '';
export const mediaUrl = t => t.mid ? `/api/kits/${encodeURIComponent(S.slug)}/media/${t.mid}`
  : t.file && t.file.startsWith('frame:') ? `/api/kits/${encodeURIComponent(S.slug)}/frame/${encodeURIComponent(t.file.slice(6))}` : '';
export const tileId = (key, pi, t) => `t-${key.replace(/[^A-Za-z0-9_-]/g, '_')}-${pi}-${String(takeId(t) || '').replace(/[^A-Za-z0-9_-]/g, '_').slice(0, 16)}`;

// A take whose thumbnail is missing: the server saves every take the moment it is made (2026-10-29), so the tile asks
// again a few times and shows the server's reason (downloading, or why Flow did not hand the take over) instead of a
// bare "not on disk yet" that stayed until the page was reloaded.
const THUMB_RETRY_S = [5, 15, 40, 90, 180];
window.kitThumbMissing = img => {
  img.classList.add('broken');
  const tile = img.closest('.tile');
  const n = +(img.dataset.tries || 0);
  if (!img.getAttribute('src')) return;
  const more = n < THUMB_RETRY_S.length;
  const again = () => {
    if (!img.isConnected || !img.classList.contains('broken') || +(img.dataset.tries || 0) > n) return;
    img.dataset.tries = n + 1;
    const u = new URL(img.src, location.href);
    u.searchParams.set('try', String(n + 1));
    img.src = u.href;
  };
  fetch(img.src, {cache: 'no-store'})
    .then(r => r.ok ? (more && again()) : r.json().then(j => {
      const why = String((j && j.error) || '');
      if (tile && why) { tile.dataset.why = why.split(': ')[0]; tile.title = why; }
    }))
    .catch(() => {});
  if (more) setTimeout(again, THUMB_RETRY_S[n] * 1000);
};
window.kitThumbLoaded = img => {
  img.classList.remove('broken');
  const tile = img.closest('.tile');
  if (tile && tile.dataset.why) { delete tile.dataset.why; tile.removeAttribute('title'); }
};

export const PART_ICON = {frame: 'image', end: 'frame-corners', video: 'video-camera', line: 'microphone', image: 'image', sheet: 'images'};
const SHORT = {frame: 'Start frame', end: 'End frame', video: 'Video', line: 'Take', image: 'Picture'};

// the status chip: colour carries the state (green approved, orange to review, ember redo, greys waiting)
export function chip(it) {
  let cls = 'p-none', ic = 'circle';
  if (it.status === 'approved') { cls = 'p-approved'; ic = 'check-circle-fill'; }
  else if (it.status === 'review') { cls = 'p-review'; ic = 'eye'; }
  else if (it.status === 'redo' && it.statusLabel === 'Redone') { cls = 'p-redone'; ic = 'sparkle-fill'; }
  else if (it.status === 'redo') { cls = 'p-redo'; ic = 'arrow-counter-clockwise'; }
  else if (it.status === 'progress') { cls = it.tone === 'bad' ? 'p-failed' : 'p-progress'; ic = it.tone === 'bad' ? 'x-circle' : 'hourglass-medium'; }
  return `<span class="pill ${cls}">${icon(ic)}${esc(it.statusLabel || '—')}</span>`;
}
export const stripClass = it => it.status === 'approved' ? 's-approved' : it.status === 'review' ? 's-review' : it.status === 'redo' ? 's-redo' : it.status === 'progress' ? 's-progress' : '';

function wordsHtml(it) {
  if (it.section === 'lines') {
    const text = it.overlap && it.words.startsWith(it.overlap)
      ? `<span class="ov" title="Repeated from the end of the line before, on purpose">${esc(it.overlap)}</span>${esc(it.words.slice(it.overlap.length))}` : esc(it.words);
    return `${leadHtml(it)} ${text}`;
  }
  return it.words ? `“${esc(it.words)}”` : `<span class="muted">${esc(it.sub || '')}</span>`;
}

// the one note a card has room for, the most important first
function topNote(it) {
  for (const p of it.parts || []) if (p.state === 'redo' && (p.note || '').trim()) return {cls: 'n-bad', ic: 'arrow-counter-clockwise', text: `Your ${SHORT[p.kind] ? SHORT[p.kind].toLowerCase() : 'take'} note: ${p.note}`};
  for (const p of it.parts || []) if (p.state === 'redo') return {cls: 'n-bad', ic: 'arrow-counter-clockwise', text: `${SHORT[p.kind] || 'Take'}: make it again with the same prompt`};
  for (const p of it.parts || []) if (p.answer) return {cls: 'n-claude', ic: 'sparkle', text: `Claude: ${p.answer}`};
  const rd = (it.notes || []).find(n => n.icon === 'redo');
  if (rd) return {cls: 'n-claude', ic: 'sparkle', text: rd.text};
  for (const p of it.parts || []) if (p.note && p.state !== 'redo') return {cls: '', ic: 'chat-circle-text', text: `Your note: ${p.note}`};
  const n = (it.notes || [])[0];
  if (n) return {cls: n.icon === 'claude' ? 'n-claude' : '', ic: n.icon === 'claude' ? 'sparkle' : n.icon === 'warn' ? 'warning' : 'info', text: (n.icon === 'claude' ? 'Claude: ' : '') + n.text};
  return {cls: '', ic: null, text: it.idea || it.sub || ''};
}

// the part the card's buttons and prompt panel act on: the cursor's part on the cursor card, else the newest part made
export function activePart(it) {
  if (S.cursor.key === it.key && it.parts[S.cursor.pi]) return S.cursor.pi;
  let pi = -1;
  it.parts.forEach((p, i) => { if ((p.takes || []).length) pi = i; });
  return pi >= 0 ? pi : 0;
}

function tile(it, pi, p, t, ti) {
  const id = tileId(it.key, pi, t);
  const cur = S.cursor.key === it.key && S.cursor.pi === pi && S.cursor.mid === takeId(t);
  const sel = S.sel.has(`${it.key}|${pi}|${takeId(t)}`);
  const badges = [
    t.approved ? `<span class="b b-ok" title="Approved">${icon('check')}</span>` : '',
    t.isNew ? '<span class="b b-new" title="The redone take">new</span>' : '',
    t.picked && !t.approved ? '<span class="b b-pick" title="Claude\'s pick">pick</span>' : '',
    p.media === 'image' ? UP4.badge(t) : '',
  ].join('');
  const chk = t.checking ? `<span class="chk spin" title="Checking the words">${icon('sparkle')}</span>`
    : t.check ? `<span class="chk c-${t.check}" title="Word check: ${t.check}"></span>` : '';
  return `<div class="tile${cur ? ' cur' : ''}${sel ? ' sel' : ''}${t.approved ? ' ap' : ''}" id="${id}" role="gridcell" aria-selected="${sel}"
    data-key="${esc(it.key)}" data-pi="${pi}" data-ti="${ti}" aria-label="${esc(p.label)} take ${t.n}${t.approved ? ', approved' : ''}">
    <img src="${thumbUrl(t)}" alt="" decoding="async" draggable="false" onerror="kitThumbMissing(this)" onload="kitThumbLoaded(this)">
    <span class="tn">${t.n}</span>${p.media === 'video' ? `<span class="tv">${icon('play-fill')}</span>` : ''}${chk}
    <span class="tb">${badges}</span>${t.saved ? `<span class="tsave" title="In the library">${icon('bookmark-simple-fill')}</span>` : ''}${sel ? `<span class="tsel">${icon('check')}</span>` : ''}</div>`;
}

function partHtml(it, p, pi, apIdx) {
  const st = p.state === 'approved' ? ' ap' : p.state === 'redo' ? ' rd' : p.state === 'review' ? ' rv' : '';
  const mk = p.state === 'approved' ? `<span class="pm c-ok">${icon('check')}</span>`
    : p.state === 'redo' ? `<span class="pm c-bad">${(p.note || '').trim() ? 'redo with note' : 'redo, same prompt'}</span>`
    : p.state === 'review' ? '' : `<span class="pm ${p.tone === 'bad' ? 'c-bad' : 'muted'}">${esc(p.statusText || '')}</span>`;
  const takes = (p.takes || []).length ? p.takes.map((t, ti) => tile(it, pi, p, t, ti)).join('')
    : `<div class="tile empty" data-key="${esc(it.key)}" data-pi="${pi}" data-ti="-1">${icon(PART_ICON[p.kind] || 'image')}<span>${esc(p.statusText || 'Not made')}</span></div>`;
  return `<div class="part${st}${pi === apIdx && S.cursor.key === it.key ? ' cur' : ''}" data-pi="${pi}"><div class="ph"><span class="pl">${esc(p.label)}</span>${mk}</div><div class="takes">${takes}</div></div>`;
}

// one panel per kind of media, its label on top: the pictures (start frames), the end frames and the videos. No box around
// them (the user, 2026-10-27): one thin vertical line between two panels.
function mediaBoxes(it, apIdx) {
  const all = it.parts.map((p, pi) => ({p, pi}));
  const boxes = [
    {label: it.section === 'frames' || it.section === 'sheets' ? 'Pictures' : 'Frames', ic: 'image', parts: all.filter(x => x.p.media !== 'video' && x.p.kind !== 'end')},
    {label: 'End frame', ic: 'frame-corners', parts: all.filter(x => x.p.media !== 'video' && x.p.kind === 'end')},
    {label: 'Videos', ic: 'video-camera', parts: all.filter(x => x.p.media === 'video')},
  ].filter(b => b.parts.length);
  return boxes.map(b => `<div class="mbox"><div class="mbox-h">${icon(b.ic)}${b.label}</div><div class="mparts">${b.parts.map(({p, pi}) => partHtml(it, p, pi, apIdx)).join('')}</div></div>`).join('');
}

// the prompt in use, under the description: double-click changes it in place (an edited prompt for Claude); the pencil
// gives Claude an optional prompt or note about this part. Both go to prompt_notes.json; the plan files stay as they are.
function promptPanel(it, apIdx) {
  const withPrompt = it.parts.map((p, pi) => ({p, pi})).filter(x => x.p.prompt || x.p.mark);
  if (!withPrompt.length) return '<div class="pp"><div class="ptext">No prompt: this one is not generated.</div></div>';
  const cur = it.parts[apIdx] || withPrompt[0].p;
  const tabs = withPrompt.map(({p, pi}) => `<button class="ptab${pi === apIdx ? ' on' : ''}" data-ppart="${pi}" data-key="${esc(it.key)}" title="Show the ${esc(p.label.toLowerCase())} prompt">${icon(PART_ICON[p.kind] || 'image')}${esc(SHORT[p.kind] || p.label)}${p.pnote ? ` ${icon(p.pnote.edited_prompt ? 'pencil-simple-fill' : 'chat-circle-text-fill', 'c-warn')}` : ''}</button>`).join('');
  const n = cur.pnote || {};
  let body;
  if (n.edited_prompt) {
    body = `<span class="planned"><b>Your edit</b>: Claude makes the next take from it.</span>${promptHtml(n.edited_prompt)}${cur.prompt ? `<span class="was">Was: ${esc(cur.prompt)}</span>` : ''}`;
  } else {
    const planned = !(cur.takes || []).length && cur.prompt ? '<span class="planned">Planned prompt, not used yet</span>' : '';
    body = planned + (cur.prompt ? promptHtml(cur.prompt) : '<span class="muted">No prompt on file for this part.</span>');
  }
  const extra = n.comment ? `<span class="edited"><b>Your prompt for Claude</b> ${esc(n.comment)}</span>` : '';
  return `<div class="pp"><div class="pph">${tabs}<span class="grow"></span>
      <button class="ibtn" data-pnote="comment" data-key="${esc(it.key)}" data-pi="${apIdx}" title="${esc(keyHint('prompt.note'))}">${icon('pencil-simple')}</button></div>
    <div class="ptext" data-pedit="${apIdx}" data-key="${esc(it.key)}" title="${esc(keyHint('prompt.edit'))}">${body}${extra}</div></div>`;
}

function actions(it, apIdx) {
  const p = it.parts[apIdx] || {};
  const can = !!p.mark;
  const b = (id, ic, cls = '', extra = '') => `<button class="ibtn ${cls}" data-act="${id}" data-key="${esc(it.key)}" title="${esc(keyHint(id))}" ${extra}>${icon(ic)}</button>`;
  const shownTake = (p.takes || []).find(t => takeId(t) === (S.cursor.key === it.key ? S.cursor.mid : p.shown));
  const frames = it.parts.some(x => x.kind === 'frame' || x.kind === 'end');
  const t4 = p.media === 'image' ? shownTake || (p.takes || []).find(t => t.approved) || (p.takes || [])[0] : null;
  return `<div class="acts">
    ${can ? b('rev.approve', 'check', `ap${p.state === 'approved' ? ' on-ok' : ''}`) : ''}
    ${can ? b('rev.redoNote', 'arrow-counter-clockwise', `rd${p.state === 'redo' ? ' on-bad' : ''}`) : ''}
    ${can ? b('rev.redoPlain', 'arrow-clockwise', 'rd') : ''}
    ${can && (p.state === 'approved' || p.state === 'redo') ? b('rev.clear', 'eraser') : ''}
    <span class="sep"></span>
    ${b('lib.save', shownTake && shownTake.saved ? 'bookmark-simple-fill' : 'bookmark-simple', shownTake && shownTake.saved ? 'on-paper' : '')}
    ${(p.takes || []).length > 1 ? b('view.compare', 'columns') : ''}
    ${t4 && t4.mid ? UP4.buttonHtml(t4.mid, 'ibtn k4').replace('data-run=', `data-key="${esc(it.key)}" data-act=`) : ''}
    ${frames ? b('gen.videos', 'film-slate') : ''}
  </div>`;
}

export function itemCard(key) {
  const it = item(key);
  if (!it) return '';
  const cur = S.cursor.key === key;
  const dim = S.sticky.has(key) && !matches(it, S.filter);
  const apIdx = activePart(it);
  const note = topNote(it);
  const tags = (it.tags || []).map(t => `<span class="tag2">${esc(t)}</span>`).join('');
  const pn = it.parts.filter(p => p.pnote);
  const marks = pn.some(p => p.pnote.edited_prompt) ? `<span class="mk" title="You edited a prompt: Claude reads it">${icon('pencil-simple-fill')}edited</span>` : '';
  const marks2 = pn.some(p => p.pnote.comment) ? `<span class="mk" title="You gave Claude a prompt for this item">${icon('chat-circle-text-fill')}note</span>` : '';
  const kind = !it.parts.length;
  return `<article class="card st-${it.status}${cur ? ' is-cur' : ''}${dim ? ' dim' : ''}" data-key="${esc(key)}" aria-label="${esc(it.title)}">
    <div class="chd"><span class="cid">${esc(it.title)}</span>${chip(it)}${cardControls(it)}${tags}${marks}${marks2}${it.saved ? `<span class="sv" title="A take is in the library">${icon('bookmark-simple-fill')}</span>` : ''}${kind ? '' : actions(it, apIdx)}</div>
    <div class="cbody"><div class="cleft"><div class="cwords"><p class="cw">${wordsHtml(it)}</p>${note.text ? `<p class="cnote ${note.cls}">${note.ic ? icon(note.ic) : ''}<span>${esc(note.text)}</span></p>` : ''}</div>
      ${kind ? '' : promptPanel(it, apIdx)}</div>${kind ? '<div></div>' : `<div class="cp">${mediaBoxes(it, apIdx)}</div>`}</div>
  </article>`;
}

export function groupRow(g, n, keys) {
  const blocks = keys.length <= 60 ? `<span class="gstrip">${keys.map(k => { const it = item(k); return `<i class="${it ? stripClass(it) : ''}" title="${esc(it ? it.title + ': ' + it.statusLabel : '')}"></i>`; }).join('')}</span>` : '';
  return `<div class="grp"><div class="gl">${g.id ? `<span class="gid">${esc(g.id)}</span>` : ''}<span class="gname">${esc(g.label || '')}</span><span class="gn">${n} ${n === 1 ? 'item' : 'items'}</span>${blocks}</div>
    ${g.note ? `<p class="gnote">${esc(g.note)}</p>` : ''}</div>`;
}

export function endRow(info) {
  const on = S.cursor.key === '__end';
  return `<div class="endc${on ? ' is-cur' : ''}" id="t-end" role="gridcell"><div class="eh">${icon('check-circle-fill')} ${esc(info.title)}</div><p>${esc(info.text)}</p>
    <p class="ek">${esc(info.keys)}</p></div>`;
}
