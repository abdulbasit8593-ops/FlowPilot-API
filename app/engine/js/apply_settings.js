async (target) => {
  // Apply settings inside the OPEN settings panel (Angular Flow, 2026-09).
  // Most settings are labelled radio groups:
  //   flow-toggles[aria-label] > mat-button-toggle > button[role=radio][aria-checked]
  // plus two menus: the model behind button[aria-label="Select model family"] and,
  // in IMAGE mode since 2026-12-04, the aspect ratio (see pickRatio).
  // The image model menu on 2026-12-10: Nano Banana Pro, 2 Lite, 2.1 and 3. Each item holds the name in
  // .label ("🍌 Nano Banana 3") and may add a note in .caption beside it (Pro: "Leaving Dec 22"); names are
  // read from .label only, so a caption never changes the match.
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const panel = () => [...document.querySelectorAll(".cdk-overlay-pane")].find((p) => p.querySelector("flow-toggles"));

  let changed = 0;
  const notes = [];
  if (!panel()) return { changedCount: 0, notes: ["the settings panel is not open"] };
  const textOf = (t) => {
    const el = t.querySelector(".toggle-text");
    return el ? (el.textContent || "").trim() : "";
  };
  const findGroup = (groupLabel) => {
    const pane = panel();
    return pane ? [...pane.querySelectorAll("flow-toggles")].find(
      (g) => (g.getAttribute("aria-label") || "").trim().toLowerCase() === groupLabel.toLowerCase()
    ) : null;
  };

  const pick = (groupLabel, wanted, matcher) => {
    const pane = panel();
    if (!pane || wanted === null || wanted === undefined || wanted === "") return;
    const group = findGroup(groupLabel);
    if (!group) {
      notes.push("group '" + groupLabel + "' not present");
      return;
    }
    const toggles = [...group.querySelectorAll("mat-button-toggle")];
    const hit = toggles.find((t) => {
      const txt = textOf(t);
      return matcher ? matcher(txt, String(wanted)) : txt.toLowerCase() === String(wanted).toLowerCase();
    });
    if (!hit) {
      notes.push("'" + wanted + "' not offered for " + groupLabel + " (has: " + toggles.map(textOf).join(", ") + ")");
      return;
    }
    const btn = hit.querySelector('button[role="radio"]') || hit.querySelector("button");
    if (!btn) return;
    if (btn.getAttribute("aria-checked") === "true") return; // already set
    btn.click();
    changed++;
  };

  // Aspect ratio. Video mode still offers it as toggles (flow-toggles "Aspect ratio": 16:9, 9:16).
  // Image mode moved it into a menu on 2026-12-04 (Chrome 158):
  //   flow-aspect-ratio-menu > button.aspect-ratio-menu-trigger[aria-label="Aspect ratio: 9:16"]
  //     whose .aspect-ratio-menu-trigger-label shows "9:16"
  //   .aspect-ratio-menu-panel[role=menu] > ... flow-menu-item > button[role=menuitemradio][aria-checked]
  //     with .label "9:16" and .caption "Stories" (14 ratios, 8:1 to 1:8)
  const ratioKey = (t) => String(t === null || t === undefined ? "" : t).replace(/\s+/g, "");
  const ratioIn = (t) => {
    const m = String(t || "").match(/(\d+)\s*:\s*(\d+)/);
    return m ? m[1] + ":" + m[2] : "";
  };
  const ratioTrigger = () => {
    const pane = panel();
    return pane ? pane.querySelector("flow-aspect-ratio-menu button, button.aspect-ratio-menu-trigger") : null;
  };
  const ratioOfTrigger = (btn) => {
    const l = btn.querySelector(".aspect-ratio-menu-trigger-label");
    return ratioIn(l ? l.textContent : "") || ratioIn(btn.getAttribute("aria-label"));
  };
  const ratioOfItem = (b) => {
    const l = b.querySelector(".label");
    return ratioIn(l ? l.textContent : "") || ratioIn(b.innerText || b.textContent);
  };
  const ratioMenu = () => document.querySelector(".aspect-ratio-menu-panel");
  const waitRatioMenuClosed = async () => {
    for (let i = 0; i < 20 && ratioMenu(); i++) await sleep(100);
  };

  const pickRatio = async (wanted) => {
    if (wanted === null || wanted === undefined || wanted === "") return;
    // Right after a mode switch the panel is being drawn again: give it a moment.
    for (let i = 0; i < 10 && !findGroup("Aspect ratio") && !ratioTrigger(); i++) await sleep(100);
    if (findGroup("Aspect ratio")) {
      pick("Aspect ratio", wanted);
      return;
    }
    const trigger = ratioTrigger();
    if (!trigger) {
      notes.push("group 'Aspect ratio' not present (no toggles and no aspect ratio menu)");
      return;
    }
    const want = ratioKey(wanted);
    if (ratioOfTrigger(trigger) === want) return; // already set
    if (!ratioMenu()) {
      trigger.click();
      for (let i = 0; i < 20 && !ratioMenu(); i++) await sleep(100);
      await sleep(120);
    }
    const menu = ratioMenu();
    if (!menu) {
      notes.push("the aspect ratio menu did not open");
      return;
    }
    const items = [...menu.querySelectorAll('[role^="menuitem"], .mat-mdc-menu-item')];
    const hit = items.find((b) => ratioOfItem(b) === want);
    // Never leave the menu open (it would sit on top of the model menu): its trigger toggles it.
    // (Flow's trigger keeps aria-expanded="false" even while its menu is open - not a usable signal.)
    const closeWithTrigger = async () => {
      const again = ratioTrigger();
      if (again) again.click();
      await waitRatioMenuClosed();
    };
    if (!hit) {
      notes.push("'" + wanted + "' not offered for Aspect ratio (has: " + items.map(ratioOfItem).join(", ") + ")");
      await closeWithTrigger();
    } else {
      hit.click();
      changed++;
      await waitRatioMenuClosed();            // an item click closes the menu (after its exit animation)
      if (ratioMenu()) await closeWithTrigger(); // still there after 2 s: it did not close
    }
    // A menu that is somehow still open is closed by the caller with a real Escape.
    await sleep(150);
  };

  // Length. Veo has "Video duration" toggles (4s, 6s, 8s; Omni 1.1 had 4s-10s until 2026-12-05). Omni 1.2 (read live on
  // 2026-12-11) has a slider instead, the same in Frames and Ingredients:
  //   flow-duration-slider > .duration-slider-header > .duration-slider-title "Length" + .duration-slider-value "12 Sec"
  //                        > mat-slider > input[type=range][aria-label="Length"] step 1, min 0, max 12 (0 = 3 s ... 12 = 15 s)
  // A script moves it like a drag: the input's value, then its input and change events (Angular Material listens to
  // both; the label and the credit cost follow). The position is worked out from the label, never assumed.
  const secsOf = (t) => {
    const m = String(t === null || t === undefined ? "" : t).match(/(\d+)/);
    return m ? parseInt(m[1], 10) : null;
  };
  const lengthSlider = () => {
    const pane = panel();
    return pane ? pane.querySelector("flow-duration-slider") : null;
  };
  const sliderInput = () => {
    const s = lengthSlider();
    return s ? s.querySelector('input[type="range"]') : null;
  };
  const sliderSecs = () => {
    const s = lengthSlider();
    const l = s ? s.querySelector(".duration-slider-value") : null;
    return l ? secsOf(l.textContent) : null;
  };
  const slideTo = async (pos) => {
    const el = sliderInput();
    if (!el) return null;
    el.value = String(pos);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    await sleep(60);
    return sliderSecs();
  };
  const pickSeconds = async (wanted) => {
    if (wanted === null || wanted === undefined || wanted === "") return;
    // Right after a model switch the panel is being drawn again: give it a moment.
    for (let i = 0; i < 10 && !findGroup("Video duration") && !lengthSlider(); i++) await sleep(100);
    if (findGroup("Video duration")) {
      pick("Video duration", wanted);
      return;
    }
    const input = sliderInput();
    if (!input) {
      notes.push("group 'Video duration' not present (no toggles and no Length slider)");
      return;
    }
    const want = secsOf(wanted);
    const before = sliderSecs();
    if (before === want) return; // already set
    const start = Number(input.value);
    const min = Number(input.min || 0), max = Number(input.max || 0), step = Number(input.step || 1) || 1;
    // where it should be (Flow's positions are 1 s apart), then every position until the label says it
    let got = null;
    const guess = before === null ? NaN : start + (want - before) / step;
    if (Number.isInteger(guess) && guess >= min && guess <= max) got = await slideTo(guess);
    const has = [];
    if (got !== want) {
      for (let pos = min; pos <= max; pos += step) {
        got = await slideTo(pos);
        if (got !== null) has.push(got + "s");
        if (got === want) break;
      }
    }
    if (got === want) {
      changed++;
    } else {
      await slideTo(start); // put it back where it was
      notes.push("'" + wanted + "' not offered for Length (has: " + has.join(", ") + ")");
    }
  };

  // The model lives in a menu.
  const pickModel = async () => {
    if (!target.modelName) return;
    const pane = panel();
    const trigger = pane ? pane.querySelector('button[aria-label="Select model family"]') : null;
    const clean = (t) => (t || "").replace("arrow_drop_down", "").replace(/\s+/g, " ").replace(/^[^A-Za-z0-9]+/, "").trim();
    const key = (t) => String(t || "").toLowerCase().replace(/[^a-z0-9.]+/g, " ").trim();
    const words = (t) => key(t).split(" ").filter(Boolean);
    if (!trigger) {
      // On 2026-12-04/05 Flow hid the model picker for the ratios only Nano Banana 2.1 offered (4:5, 2:3, 21:9 ...)
      // and switched to 2.1 itself. The settings summary still names the model: "🍌 Nano Banana 2.1 <icon> x1".
      // (2026-12-10: the picker stays for those ratios and offers 2.1 and 3; Pro is switched to Nano Banana 3.)
      const sum = document.querySelector('button[aria-label="Settings trigger"] .settings-summary');
      let shown = "";
      if (sum) {
        const c = sum.cloneNode(true);
        c.querySelectorAll("mat-icon").forEach((m) => m.remove());
        shown = clean(c.textContent).replace(/\s*\bx\d\s*$/i, "").trim();
      }
      if (!shown) notes.push("model trigger not present");
      else if (key(shown) !== key(target.modelName)) {
        notes.push("model picker not shown: Flow uses " + shown + " for this aspect ratio");
      }
    } else {
      const current = clean(trigger.innerText);
      if (key(current) !== key(target.modelName)) {
        // The aspect ratio menu's items are menu items too: never take them for models.
        const menuItems = () => [...document.querySelectorAll('button[role="menuitem"], .mat-mdc-menu-item')]
          .filter((b) => !b.closest(".aspect-ratio-menu-panel"));
        trigger.click();
        for (let i = 0; i < 20 && !menuItems().length; i++) await sleep(100);
        await sleep(120);
        const items = menuItems();
        const label = (b) => {
          const l = b.querySelector(".label") || b.querySelector(".item-text") || b;
          return clean(l.innerText);
        };
        // The same name, else the shortest one holding every word asked for
        // ("Omni 1.2" -> "Omni 1.2 Flash"; "Veo 3.1 Lite" is not the [Lower Priority] one).
        const want = key(target.modelName), wantWords = words(target.modelName);
        const hit = items.find((b) => key(label(b)) === want) ||
                    items.filter((b) => { const w = words(label(b)); return wantWords.every((x) => w.includes(x)); })
                         .sort((a, b) => label(a).length - label(b).length)[0];
        if (hit) {
          hit.click();
          changed++;
          await sleep(300);
        } else {
          // the menu stays open: the caller closes it with a real Escape
          notes.push("model '" + target.modelName + "' not offered (has: " + items.map(label).join(", ") + ")");
        }
      }
    }
  };

  const modeNow = () => {
    const g = findGroup("Mode");
    const on = g ? [...g.querySelectorAll("mat-button-toggle")].find((t) => {
      const b = t.querySelector('button[role="radio"]');
      return b && b.getAttribute("aria-checked") === "true";
    }) : null;
    return on ? textOf(on).toLowerCase() : "";
  };

  // Mode first: it decides which other groups exist.
  pick("Mode", target.mode);
  await sleep(250);
  const video = String(target.mode || modeNow()).toLowerCase() === "video";

  if (String(target.mode || "").toLowerCase() !== "image") {
    pick("Video type", target.subMode);
    await sleep(200);
  }
  // Video: the model right after the type (2026-12-11). Omni 1.2 has groups of its own (the Length slider, "Video
  // resolution") that the Veo models lack, so its settings exist only once it is picked. Image mode keeps the model
  // last, as before.
  if (video) await pickModel();
  await pickRatio(target.aspectRatio);
  pick("Video resolution", target.resolution);
  await pickSeconds(target.seconds);
  // Quantity: the UI now says x1..x4 (it used to be 1x) — match on the digit.
  pick("Output count", target.quantity, (txt, want) => {
    const a = (txt.match(/\d/) || [])[0];
    const b = (String(want).match(/\d/) || [])[0];
    return a && b && a === b;
  });
  if (!video) await pickModel();
  // Nano Banana 3's own groups (read live 2026-12-10): "Image resolution" (1k, 2k) and "Thinking level" (Low, Medium,
  // High; Nano Banana 2.1 has this one too). Pro has neither: they appear only once the model is picked, so they come
  // after it, in the same pass. The user (2026-12-10): 2k and High (app/engine/settings.py with_model_defaults).
  const pickImageOption = async (groupLabel, wanted) => {
    if (wanted === null || wanted === undefined || wanted === "") return;
    for (let i = 0; i < 10 && !findGroup(groupLabel); i++) await sleep(100);   // the panel is drawn again after a model switch
    pick(groupLabel, wanted);
  };
  if (!video) {
    await pickImageOption("Image resolution", target.imageResolution);
    await pickImageOption("Thinking level", target.thinkingLevel);
  }
  await sleep(200);
  return { changedCount: changed, notes: notes };
}
