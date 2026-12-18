// The virtual list: one card per row, fixed row heights, only the rows in view (+ overscan) are in the DOM.
// Rows are absolutely placed inside a spacer; scrolling mounts and unmounts rows and never touches the others.
export class VList {
  constructor(scroller, host, {render, overscan = 700}) {
    this.sc = scroller; this.host = host; this.render = render; this.overscan = overscan;
    this.rows = []; this.tops = []; this.total = 0; this.mounted = new Map();   // row id -> element
    this.pinned = new Set(); this.deferred = new Set();       // a row being edited stays mounted and is not redrawn
    this.raf = 0;
    this.listTop = 0;
    // how far each row's takes strip (.cp) is scrolled sideways, by row id: a redraw (a click, a mark, a poll) or a
    // remount puts it back, so the newest takes stay in view (the user, 2026-10-29)
    this.hx = new Map();
    scroller.addEventListener('scroll', () => this.schedule(), {passive: true});
    host.addEventListener('scroll', e => {
      const t = e.target;
      if (!t.classList || !t.classList.contains('cp')) return;
      const row = t.closest('.vrow'); if (!row) return;
      if (t.scrollLeft) this.hx.set(row.dataset.row, t.scrollLeft); else this.hx.delete(row.dataset.row);
    }, {capture: true, passive: true});
    new ResizeObserver(() => { this.measure(); this.schedule(); }).observe(scroller);
    if (host.previousElementSibling) new ResizeObserver(() => { this.measure(); this.schedule(); }).observe(host.previousElementSibling);
  }
  measure() { this.listTop = this.host.offsetTop; }
  schedule() { if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this.update(); }); }

  setRows(rows) {
    this.rows = rows;
    this.index = new Map();
    let y = 0;
    this.tops = rows.map((r, i) => { this.index.set(r.id, i); const t = y; y += r.h; return t; });
    this.total = y;
    this.host.style.height = `${y}px`;
    // rows that left the list go; rows still here move to their new place
    for (const [id, el] of this.mounted) {
      const i = this.index.get(id);
      if (i === undefined) { el.remove(); this.mounted.delete(id); }
      else el.style.transform = `translateY(${this.tops[i]}px)`;
    }
    this.measure();
    this.update();
  }

  range() {
    const top = this.sc.scrollTop - this.listTop - this.overscan;
    const bottom = this.sc.scrollTop - this.listTop + this.sc.clientHeight + this.overscan;
    let lo = 0, hi = this.rows.length - 1, first = this.rows.length;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (this.tops[m] + this.rows[m].h > top) { first = m; hi = m - 1; } else lo = m + 1; }
    let last = first;
    while (last < this.rows.length && this.tops[last] < bottom) last++;
    return [first, last];
  }

  update() {
    const [a, b] = this.range();
    const want = new Set();
    for (let i = a; i < b; i++) want.add(this.rows[i].id);
    for (const [id, el] of this.mounted) if (!want.has(id) && !this.pinned.has(id)) { el.remove(); this.mounted.delete(id); }
    const frag = document.createDocumentFragment(), added = [];
    for (let i = a; i < b; i++) {
      const r = this.rows[i];
      if (this.mounted.has(r.id)) continue;
      const el = document.createElement('div');
      el.className = 'vrow';
      el.style.height = `${r.h}px`;
      el.style.transform = `translateY(${this.tops[i]}px)`;
      el.dataset.row = r.id;
      el.innerHTML = this.render(r);
      this.mounted.set(r.id, el);
      frag.appendChild(el);
      if (this.hx.has(r.id)) added.push(r.id);
    }
    if (frag.childNodes.length) this.host.appendChild(frag);
    for (const id of added) this.restoreX(id);
  }

  // the takes strip back where the user left it (the browser clamps it if the row has fewer takes now)
  restoreX(id) {
    const x = this.hx.get(id), el = this.mounted.get(id);
    const cp = x && el ? el.querySelector('.cp') : null;
    if (cp) cp.scrollLeft = x;
  }

  // re-render one row if it is in the DOM (an item changed); nothing else moves
  refresh(id) {
    const el = this.mounted.get(id);
    const i = this.index ? this.index.get(id) : undefined;
    if (!el || i === undefined) return false;
    const a = document.activeElement;
    if (this.pinned.has(id) || (a && el.contains(a) && a.matches('textarea, input'))) { this.deferred.add(id); return false; }
    el.innerHTML = this.render(this.rows[i]);
    this.restoreX(id);
    return true;
  }
  refreshAll() { for (const id of this.mounted.keys()) this.refresh(id); }
  pin(id) { this.pinned.add(id); }
  unpin(id) {
    this.pinned.delete(id); this.deferred.delete(id);
    if (this.index && this.index.has(id)) this.refresh(id);
    else { const el = this.mounted.get(id); if (el) { el.remove(); this.mounted.delete(id); } }
    this.update();
  }
  el(id) { return this.mounted.get(id) || null; }

  // scroll so the row is fully visible: its top a quarter down the view (KEYBOARD.md "Scroll into view")
  reveal(id, instant) {
    const i = this.index ? this.index.get(id) : undefined;
    if (i === undefined) return;
    const top = this.listTop + this.tops[i], h = this.rows[i].h;
    const vt = this.sc.scrollTop, vh = this.sc.clientHeight;
    if (top >= vt && top + h <= vt + vh) return;
    const target = h > vh ? top : Math.max(0, top - Math.round(vh / 4));
    this.sc.scrollTo({top: target, behavior: instant ? 'auto' : 'smooth'});
  }
  visible(id) {
    const i = this.index ? this.index.get(id) : undefined;
    if (i === undefined) return false;
    const top = this.listTop + this.tops[i], h = this.rows[i].h;
    return top >= this.sc.scrollTop - 2 && top + h <= this.sc.scrollTop + this.sc.clientHeight + 2;
  }
  firstVisible(pred) {
    const [a, b] = this.range();
    for (let i = a; i < b; i++) { const r = this.rows[i]; if (pred(r) && this.visible(r.id)) return r; }
    return null;
  }
}
