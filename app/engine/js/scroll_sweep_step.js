async () => {
  // One downward step of a sweep. Returns reachedBottom once the real scroller
  // can go no further.
  // #include _scroller
  const el = flowScroller();
  if (!el) return { reachedBottom: false, scrollTop: 0, found: false, error: "No grid container found on this page." };

  const before = el.scrollTop;
  const step = Math.max(300, Math.round(el.clientHeight * 0.75));
  el.scrollTop = before + step;
  el.dispatchEvent(new Event("scroll", { bubbles: true }));
  await new Promise((r) => setTimeout(r, 900)); // let CDK materialise the rows

  let reachedBottom = el.scrollTop <= before + 1;
  if (reachedBottom) {
    // Flow lazy-loads more pages at the bottom: wait, nudge, and re-check
    // before declaring the end.
    await new Promise((r) => setTimeout(r, 1200));
    el.scrollTop = el.scrollTop + 120;
    el.dispatchEvent(new Event("scroll", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 400));
    reachedBottom = el.scrollTop <= before + 1;
  }
  return {
    reachedBottom,
    found: true,
    scrollTop: Math.round(el.scrollTop),
    clientHeight: el.clientHeight,
    scrollHeight: el.scrollHeight
  };
}
