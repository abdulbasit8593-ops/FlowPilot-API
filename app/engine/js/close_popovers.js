() => {
  // Dismiss any open CDK overlay (settings panel, media picker, menus) so the
  // next interaction is not swallowed by a backdrop. Flow's mobile picker
  // (flow-mobile-add-menu, a full-screen dialog in a tab narrower than ~840 px)
  // has no backdrop and ignores a scripted Escape: its own Close button closes it.
  let closed = 0;
  document.querySelectorAll(".cdk-overlay-backdrop").forEach((b) => { b.click(); closed++; });
  document.querySelectorAll(".cdk-overlay-pane flow-mobile-add-menu button[aria-label='Close']").forEach((b) => { b.click(); closed++; });
  if (!closed) {
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  }
  return { ok: true, closed: closed };
}
