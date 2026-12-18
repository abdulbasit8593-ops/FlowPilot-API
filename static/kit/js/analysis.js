// "How I read this video" (KIT_STANDARD section 2): analysis.md + analysis.json, in the look of the fit-check page:
// a serif headline, a muted takeaway, a row of stat tiles, then one card per section with plain tables. Collapsible;
// the open / closed state is remembered per kit.
import {S} from './store.js';
import {api, esc, icon, store as LS} from './util.js';

let data = null;

export async function loadAnalysis() {
  try { data = await api(`/api/kits/${encodeURIComponent(S.slug)}/analysis`); }
  catch (e) { data = null; }
  return data;
}

export function analysisHtml() {
  if (!data || !data.exists) return '';
  const k = `kit:${S.slug}:analysis`;
  const open = LS.get(k, true);
  const tiles = (data.tiles || []).map(t => `<div class="tile-s ${t.tone ? 'tone-' + esc(t.tone) : ''}"><span class="tl">${esc(t.label)}</span>
    <span class="tnum">${esc(t.value)}${t.unit ? `<span class="tu">${esc(t.unit)}</span>` : ''}</span>${t.sub ? `<span class="tsub">${esc(t.sub)}</span>` : ''}</div>`).join('');
  const cards = (data.sections || []).map(s => `<section class="acard">${s.title ? `<h2>${esc(s.title)}</h2>` : ''}<div class="md">${s.html}</div></section>`).join('');
  return `<section class="an${open ? ' open' : ''}" id="analysis">
    <button class="an-toggle" aria-expanded="${open}" data-an-toggle>${icon('caret-right')}<span>How I read this video</span>${data.status ? `<span class="an-status">${esc(data.status)}</span>` : ''}</button>
    ${open ? `<div class="an-body">
      <header><h1 class="an-title">${esc(data.title || S.kit && S.kit.title || S.slug)}</h1>${data.takeaway ? `<p class="an-take">${data.takeaway}</p>` : ''}</header>
      ${tiles ? `<div class="an-tiles">${tiles}</div>` : ''}
      ${cards}
    </div>` : ''}
  </section>`;
}

export function toggleAnalysis() {
  const k = `kit:${S.slug}:analysis`;
  LS.set(k, !LS.get(k, true));
}
