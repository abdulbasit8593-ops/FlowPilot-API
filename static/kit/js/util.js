// Small shared helpers: escaping, API calls, storage that never throws, icons.
export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
export const icon = (name, cls = '') => `<svg class="ic ${cls}" aria-hidden="true"><use href="#ph-${name}"/></svg>`;

export async function api(path, opts = {}) {
  const o = {...opts, headers: {'Content-Type': 'application/json', ...(opts.headers || {})}};
  if (o.body && typeof o.body !== 'string') o.body = JSON.stringify(o.body);
  const r = await fetch(path, {cache: 'no-store', ...o});
  let d;
  try { d = await r.json(); } catch (e) { throw new Error(`${r.status} ${r.statusText}`); }
  if (!d.success) throw new Error(typeof d.error === 'string' ? d.error : JSON.stringify(d.error));
  return d;
}

export const store = {
  get(k, d = null) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* the page works without it */ } },
};

export function clock(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return isNaN(d) ? '' : d.toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
}

export function ago(sec) {
  if (!sec) return '';
  const s = Math.max(0, Date.now() / 1000 - sec);
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

// Flow's @[name](id) mentions in prompts, shown as chips
export function promptHtml(p) {
  return esc(p || '').replace(/@\[([^\]\n]{1,200})\](?:\(([0-9a-fA-F-]{36})\))?/g, (_, name) => `<span class="mention">@${name}</span>`).replace(/\n/g, '<br>');
}

export const prefersReducedMotion = () => { try { return matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (e) { return false; } };
