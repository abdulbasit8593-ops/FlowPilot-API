// Shared partial: Flow's asset picker. The "+" add menu, a Start / End slot's picker and the prompt's "@" menu are one
// panel, drawn in one of Flow's two layouts:
//   desktop  (the tab 840 px wide or more) a .cdk-overlay-pane popover holding flow-add-menu-popover-content
//   mobile   (a narrower tab) a full-screen div.mobile-overlay[role=dialog] in a .cdk-overlay-pane holding
//            flow-mobile-add-menu: a "Select project" mat-select and a Close button, a type filter ("All" / "Images"),
//            the search box, an icon-only "Upload media" button, then the same flow-add-menu-asset-item entries
//            (button.asset-item[role=option]). A click on an entry takes it at once: no "Add to prompt", nothing is
//            highlighted, and typing "@" leaves the focus on the page instead of the search box.
// 2026-12-11: three FlowPilot windows side by side (the generation tab and two project lanes, each a third of the
// screen) made every tab 670 px wide, Flow switched to the mobile layout and every @ mention, start frame and upload
// failed with "did not open" - the panel was there, under the other name.
const FLOW_PICKER_SEL = "flow-add-menu-popover-content, flow-mobile-add-menu";
const flowPickerPane = () =>
  [...document.querySelectorAll(".cdk-overlay-pane")].find((p) => p.querySelector(FLOW_PICKER_SEL)) || null;
const flowPickerMobile = (pane) => !!(pane && pane.querySelector("flow-mobile-add-menu"));
const flowPickerSearch = (pane) =>
  pane ? pane.querySelector("input.search-input, input[aria-label='Search assets'], input") : null;
