// One picture viewer for the Scenes and Document tabs: a list of pictures over the whole window, the arrows move through
// them, Esc closes. Items: {src, title, sub}. (It replaces the Scenes tab's viewer of the AI frames, 2026-10-27.)
import {esc, icon} from './util.js';

let lb = null, items = [], onClose = null;

function build() {
  lb = document.createElement('div');
  lb.className = 'sslb'; lb.hidden = true; lb.setAttribute('role', 'dialog'); lb.setAttribute('aria-modal', 'true');
  lb.innerHTML = `<div class="sslb-top"><span class="sslb-count"></span><span class="grow"></span><span class="muted small">← → move · Esc closes</span><button class="ibtn" data-lb="close" title="Close (Esc)">${icon('x')}</button></div>
    <div class="sslb-stage"><button class="ibtn sslb-nav" data-lb="prev" title="Previous (←)">${icon('caret-left')}</button><div class="sslb-box"><img class="sslb-img" alt="" decoding="async"></div><button class="ibtn sslb-nav" data-lb="next" title="Next (→)">${icon('caret-right')}</button></div>
    <div class="sslb-cap"><b></b><span></span></div>`;
  lb.addEventListener('click', e => {
    const b = e.target.closest('[data-lb]');
    if (b) { const a = b.dataset.lb; if (a === 'close') close(); else show(lb.i + (a === 'next' ? 1 : -1)); return; }
    if (!e.target.closest('.sslb-img, .sslb-cap, .sslb-top')) close();
  });
  document.body.appendChild(lb);
}

export function open(list, i = 0, closed = null) {
  if (!list || !list.length) return;
  if (!lb) build();
  items = list; onClose = closed;
  lb.hidden = false; lb.i = -1;
  show(i);
}
export const isOpen = () => !!(lb && !lb.hidden);
export const index = () => (lb ? lb.i : -1);

function show(i) {
  const n = Math.max(0, Math.min(items.length - 1, i));
  if (n === lb.i) return;
  lb.i = n;
  const x = items[n];
  lb.querySelector('.sslb-img').src = x.src;
  lb.querySelector('.sslb-count').textContent = items.length > 1 ? `${n + 1} / ${items.length}` : '';
  lb.querySelector('.sslb-cap b').textContent = x.title || '';
  lb.querySelector('.sslb-cap span').innerHTML = x.subHtml || esc(x.sub || '');
  lb.querySelector('[data-lb="prev"]').disabled = n === 0;
  lb.querySelector('[data-lb="next"]').disabled = n === items.length - 1;
  for (const k of [n - 1, n + 1]) if (items[k]) { const im = new Image(); im.src = items[k].src; }
}

export function close() {
  if (!isOpen()) return;
  lb.hidden = true;
  const cb = onClose, i = lb.i;
  onClose = null;
  if (cb) cb(i);
}

// every key while it is open
export function onKey(c) {
  if (!isOpen()) return false;
  if (c === 'Escape') close();
  else if (c === 'ArrowRight' || c === 'ArrowDown') show(lb.i + 1);
  else if (c === 'ArrowLeft' || c === 'ArrowUp') show(lb.i - 1);
  else if (c === 'Home') show(0);
  else if (c === 'End') show(items.length - 1);
  return true;
}
