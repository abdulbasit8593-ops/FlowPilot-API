({ action, cands, name, index: at }) => {
  // Flow's "@" menu (the asset picker that opens when "@" is typed in the
  // prompt), in either of Flow's layouts (see _add_menu). action:
  //   "state" -> {open, mobile, focused, search, items: [{title, active}], count, activeIndex}
  //   "find"  -> {...state, index, by, title, sameTitle} - the entry for the wanted image:
  //              its id / thumbnail tokens (`cands`) first (by "id"), then its title
  //   "item"  -> the entry element at `index` (the caller clicks it for real)
  //   "add"   -> the "Add to prompt" button (desktop; the mobile layout takes an entry on the click)
  //   "input" -> the search box (the mobile layout leaves the focus on the page after "@": the caller
  //              clicks it for real before typing the name)
  // #include _media_match
  // #include _add_menu
  const pane = flowPickerPane();
  if (!pane) return action === "item" || action === "add" || action === "input" ? null : { open: false };
  const norm = (s) => String(s || "").replace(/\s+/g, " ").trim().toLowerCase();
  const items = [...pane.querySelectorAll("flow-add-menu-asset-item")];
  const host = (it) => it.parentElement || it;
  const titleOf = (it) => ((it.querySelector(".asset-title") || {}).textContent || "").trim();
  const input = flowPickerSearch(pane);
  if (action === "item") return items[at] || null;
  if (action === "input") return input || null;
  if (action === "add") {
    return [...pane.querySelectorAll("button")].find((b) => norm(b.innerText) === "add to prompt") || null;
  }
  const list = items.map((it) => ({ title: titleOf(it), active: /asset-item-active/.test(host(it).className || "") }));
  const activeIndex = list.findIndex((x) => x.active);
  const base = {
    open: true,
    mobile: flowPickerMobile(pane),
    // the mobile panel shows a spinner where its project selector goes for a second or two, then moves its
    // rows by ~20 px: a real click measured before that lands beside its target
    loading: !!pane.querySelector(".project-selector-loading"),
    focused: !!(input && document.activeElement === input),
    search: input ? input.value : null,
    items: list.slice(0, 12),
    count: items.length,
    activeIndex,
  };
  if (action !== "find") return base;

  const want = flowWanted(cands);
  let index = want.length ? items.findIndex((it) => flowImgMatches(it.querySelector("img"), want)) : -1;
  let by = index >= 0 ? "id" : null;
  const wn = norm(name);
  const stem = wn.replace(/\.[a-z0-9]{2,5}$/, "");
  if (index < 0 && wn) index = items.findIndex((it) => norm(titleOf(it)) === wn);
  if (index < 0 && stem) index = items.findIndex((it) => norm(titleOf(it)).replace(/\.[a-z0-9]{2,5}$/, "") === stem);
  if (index < 0 && wn) index = items.findIndex((it) => norm(titleOf(it)).startsWith(wn));
  if (index >= 0 && !by) by = "title";
  const dupes = index >= 0 ? items.filter((it) => norm(titleOf(it)) === norm(titleOf(items[index]))).length : 0;
  return { ...base, index, by, title: index >= 0 ? titleOf(items[index]) : null, sameTitle: dupes };
}
