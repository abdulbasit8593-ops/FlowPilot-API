() => {
      const allElements = Array.from(document.querySelectorAll('button, input, [role="textbox"], [role="tab"], [role="dialog"], [aria-haspopup], video, img, span, div.sc-273a6a40-0, div.sc-5496b68c-0'));

      const elementsMap = allElements.map((el, index) => {
        const tag = el.tagName.toLowerCase();
        const classes = Array.from(el.classList);
        const role = el.getAttribute("role") || "";
        const id = el.getAttribute("id") || "";
        const ariaHasPopup = el.getAttribute("aria-haspopup") || "";
        const dataState = el.getAttribute("data-state") || "";

        let text = "";
        if (el.children.length === 0 || tag === "span" || tag === "button") {
          text = el.textContent.trim();
        }

        if (tag === "div" && classes.length === 0 && !role && !ariaHasPopup) return null;
        if (text.length > 200) text = text.substring(0, 200) + "...";

        return {
          index,
          tag,
          classes,
          role,
          id,
          ariaHasPopup,
          dataState,
          text,
          width: el.getBoundingClientRect().width,
          height: el.getBoundingClientRect().height
        };
      }).filter(Boolean);

      return {
        url: window.location.href,
        title: document.title,
        elementCount: elementsMap.length,
        elements: elementsMap
      };
    }
