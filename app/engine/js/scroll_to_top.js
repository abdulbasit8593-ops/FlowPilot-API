() => {
  // #include _scroller
  const el = flowScroller();
  if (!el) return false;
  el.scrollTop = 0;
  el.dispatchEvent(new Event("scroll", { bubbles: true }));
  return true;
}
