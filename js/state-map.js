/* =====================================================
   state-map.js  -  interactive "respondents by state" map on survey-results.html
   No libraries: the state outlines in content/map/us-states-svg.json are already projected to SVG
   coordinates by py/analyze_survey.py (same projection and Alaska/Hawaii insets as the PNG).

   The counts, colors, partner states and sizes come from the figure's "map" entry in
   content/survey_results.json, so Python (PNG) and this file always use the same values.
   Counts below the small-group threshold arrive as null and are shown as "<5".

   Usage (from js/survey-results.js):  StateMap.mount(figureElement, figure.map)
   If anything fails, the promise rejects and the static PNG in the figure stays visible.
   ===================================================== */

const StateMap = (() => {
  const SVG_NS = "http://www.w3.org/2000/svg";

  // Small helper: an SVG element with attributes
  function el(name, attrs, parent) {
    const node = document.createElementNS(SVG_NS, name);
    Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, v));
    if (parent) parent.appendChild(node);
    return node;
  }

  // Same rule as the PNG: dark text on light circles, light text on dark ones
  function textOn(hex, light, dark) {
    const c = hex.replace("#", "");
    const [r, g, b] = [0, 2, 4].map(i => parseInt(c.slice(i, i + 2), 16) / 255)
      .map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 ? dark : light;
  }

  const fmt = n => Number(n).toLocaleString("en-US");

  async function mount(figure, map) {
    const response = await fetch(map.shapes, { cache: "no-cache" });
    if (!response.ok) throw new Error(map.shapes + " could not be loaded (status " + response.status + ")");
    const geo = await response.json();
    build(figure, map, geo);
    figure.dispatchEvent(new CustomEvent("statemap:ready", { bubbles: true }));
  }

  function build(figure, map, geo) {
    const C = map.colors;
    const S = map.sizes;
    const groups = map.groups;
    const W = geo.width, H = geo.height;
    const PT = W / S.figure_width_pt;                 // one PNG point in SVG units
    const byName = Object.fromEntries(map.states.map(s => [s.name, s]));
    const partners = new Set(map.partners);
    const min = map.min_cell;

    // ---- text for one state, used by the tooltip (visual) and aria-label (spoken) ----
    function countText(v, spoken) {
      return v === null ? (spoken ? "fewer than " + min : "<" + min) : fmt(v);
    }
    function stateText(name, spoken) {
      const s = byName[name] || {};
      // null means "hidden, fewer than min" and must stay null; only a missing value counts as 0
      return name + ": " + groups.map(g => countText(g.id in s ? s[g.id] : 0, spoken) + " " + g.unit).join(", ");
    }

    // ---- page structure: toolbar, legend, map stage (svg + tooltip), live region ----
    const root = document.createElement("div");
    root.className = "state-map";
    // "Show" buttons: one per group (its color dot is the legend) and "Both"
    const modes = groups.map(g => ({ id: g.id, label: g.label, color: g.color, n: g.n }))
      .concat([{ id: "both", label: "Both" }]);
    root.innerHTML =
      '<div class="map-toggle" role="group" aria-label="Show responses from">' +
        '<span class="map-toggle-label" aria-hidden="true">Show</span>' +
        modes.map(m => '<button type="button" class="btn" data-mode="' + m.id + '"></button>').join("") +
      "</div>" +
      // The key sits inside the map's box, in the empty ocean at the lower right (moved under the map on phones)
      '<div class="map-stage"><div class="map-tip" role="presentation" hidden></div>' +
        '<div class="map-key" aria-hidden="true"><p class="map-key-title">Responses per state</p></div></div>' +
      '<p class="visually-hidden" aria-live="polite"></p>';
    root.querySelectorAll(".map-toggle button").forEach((b, i) => {
      const m = modes[i];
      if (m.color) {
        const dot = document.createElement("span");
        dot.className = "sw dot";
        dot.style.background = m.color;
        dot.setAttribute("aria-hidden", "true");
        b.append(dot);
      }
      const text = document.createElement("span");
      text.textContent = m.label;
      b.append(text);
      if (m.n !== undefined) b.title = m.label + " (n = " + fmt(m.n) + ")";
    });

    // The partner-state swatch sits in the key beside the map, under the circle sizes
    // (the group colors are on the buttons)
    const partnerKey = document.createElement("p");
    partnerKey.className = "map-key-partner";
    partnerKey.innerHTML = '<span class="sw box" style="background:' + C.highlight_fill + ";border-color:" +
      C.highlight_edge + '"></span>';
    partnerKey.append(map.partner_label);
    root.querySelector(".map-key").appendChild(partnerKey);

    // ---- the SVG ----
    const PAD_TOP = 30, PAD_RIGHT = 80, PAD_BOTTOM = 10;   // room for labels and Northeast callouts
    const VB_W = W + 8 + PAD_RIGHT;
    const stage = root.querySelector(".map-stage");
    const svg = el("svg", {
      viewBox: "-8 " + -PAD_TOP + " " + VB_W + " " + (H + PAD_TOP + PAD_BOTTOM),
      role: "group",
      "aria-label": "Map of respondents by state.Use the arrow keys to move between states.",
    });
    stage.prepend(svg);
    const layer = name => el("g", { class: name }, svg);
    const statesG = layer("states");
    const partnerG = layer("partner-outlines");
    const marksG = layer("marks");
    const labelsG = layer("labels");
    const focusG = layer("focus-outline");
    [partnerG, marksG, labelsG, focusG].forEach(g => g.setAttribute("aria-hidden", "true"));

    // States: one focusable path each, in A-Z order (that is also the arrow-key order)
    const shapes = geo.states.slice().sort((a, b) => a.name.localeCompare(b.name));
    const pathOf = {};
    shapes.forEach((s, i) => {
      const p = el("path", {
        d: s.d, class: "state" + (partners.has(s.name) ? " partner" : ""), "data-name": s.name,
        tabindex: i === 0 ? "0" : "-1", role: "button", "aria-label": stateText(s.name, true) + (partners.has(s.name) ? " (project partner state)" : ""),
        fill: partners.has(s.name) ? C.highlight_fill : C.state_fill, stroke: C.state_edge,
      }, statesG);
      pathOf[s.name] = p;
      if (partners.has(s.name)) {
        el("path", { d: s.d, fill: "none", stroke: C.highlight_edge, "stroke-width": 2.3 }, partnerG);
      }
    });
    const focusOutline = el("path", { d: "", fill: "none", stroke: C.ink, "stroke-width": 3 }, focusG);

    // ---- circle sizes: area proportional to count, one scale for all groups and modes ----
    const radius = v => (S.max_pt / 2) * PT * Math.sqrt(v / S.top);
    const SMALL = Math.max((S.small_pt / 2) * PT, 4);     // "<5": small dot filled with the group color
    const markR = (g, s) => (s[g.id] === null ? SMALL : s[g.id] > 0 ? Math.max(radius(s[g.id]), SMALL) : 0);

    // ---- size key, beside the map. Drawn in screen pixels at the map's current scale, so its
    // circles match the map's circles while its text stays readable at any width ----
    const keyBox = root.querySelector(".map-key");
    const keySvg = el("svg", {});
    keyBox.insertBefore(keySvg, keyBox.querySelector(".map-key-partner"));   // circles above the partner swatch
    function drawKey() {
      const scale = svg.getBoundingClientRect().width / VB_W;      // screen pixels per SVG unit
      if (!scale) return;
      keySvg.replaceChildren();
      const vals = S.legend_values.slice().sort((a, b) => b - a);
      const rs = vals.map(v => radius(v) * scale);
      const rmax = rs[0], dot = Math.max(SMALL * scale, 2.5);
      const label = (x, y, text) => {
        const t = el("text", { x, y, "dominant-baseline": "central", class: "key-text" }, keySvg);
        t.textContent = text;
        return x + t.getComputedTextLength();
      };
      const ring = (cx, cy, r) =>
        el("circle", { cx, cy, r, fill: "none", stroke: C.ink_secondary, "stroke-width": 1.2 }, keySvg);
      let w = 0, h = 0;
      if (rmax >= 22) {
        // Nested circles on one baseline, each labeled at its top
        const cx = rmax + 2, base = 2 * rmax + 2, lx = 2 * rmax + 14;
        vals.forEach((v, i) => {
          const r = rs[i], top = base - 2 * r;
          ring(cx, base - r, r);
          el("line", { x1: cx, y1: top, x2: lx - 4, y2: top, stroke: C.ink_secondary, "stroke-width": 0.8,
            "stroke-dasharray": "2 2" }, keySvg);
          w = Math.max(w, label(lx, top, fmt(v)));
        });
        if (min > 1) {      // "fewer than 5" entry only when small counts are hidden
          const y = base + 16;
          el("circle", { cx: 2 + dot, cy: y, r: dot, fill: C.ink_secondary }, keySvg);
          w = Math.max(w, label(2 + 2 * dot + 6, y, "fewer than " + min));
          h = y + 9;
        } else {
          h = base + 2;
        }
      } else {
        // Small screens: one row, smallest first
        let x = 2;
        const cy = Math.max(rmax, 9) + 2;
        vals.slice().reverse().forEach((v, i) => {
          const r = rs[vals.length - 1 - i];
          ring(x + r, cy, r);
          x = label(x + 2 * r + 4, cy, fmt(v)) + 14;
        });
        if (min > 1) {
          el("circle", { cx: x + dot, cy, r: dot, fill: C.ink_secondary }, keySvg);
          w = label(x + 2 * dot + 4, cy, "fewer than " + min);
        } else {
          w = x - 14;
        }
        h = 2 * cy;
      }
      keySvg.setAttribute("width", Math.ceil(w + 2));
      keySvg.setAttribute("height", Math.ceil(h));
      placeKey(scale);
    }

    // The key goes in the open ocean at the lower right of the map. Measure that space at the current
    // size (everything east of the coastline below the key's top edge); if the key does not fit there,
    // it moves under the map instead, so it never covers a state.
    const coast = [];
    geo.states.forEach(s => {
      const nums = (s.d.match(/-?\d+(?:\.\d+)?/g) || []).map(Number);
      for (let i = 0; i + 1 < nums.length; i += 2) coast.push([nums[i], nums[i + 1]]);
    });
    const VB_RIGHT = W + PAD_RIGHT, VB_BOTTOM = H + PAD_BOTTOM;
    function placeKey(scale) {
      keyBox.classList.remove("below");
      if (window.matchMedia("(max-width: 600px)").matches) { keyBox.classList.add("below"); return; }
      const w = keyBox.offsetWidth / scale, h = keyBox.offsetHeight / scale;
      const top = VB_BOTTOM - h;
      const east = Math.max(0, ...coast.filter(v => v[1] >= top).map(v => v[0])) + 6;   // 6 units of margin
      keyBox.classList.toggle("below", VB_RIGHT - east < w);
    }

    // ---- draw circles and labels for the current mode ----
    let mode = "both";
    function draw() {
      marksG.replaceChildren();
      labelsG.replaceChildren();
      const active = mode === "both" ? groups : groups.filter(g => g.id === mode);
      const marks = [];
      geo.states.forEach(shape => {
        const s = byName[shape.name];
        if (!s) return;
        const present = active.filter(g => s[g.id] === null || s[g.id] > 0);
        present.forEach((g, i) => {
          let off = 0;
          if (present.length === 2) {            // two groups in one state: side by side, as in the PNG
            const other = present[1 - i];
            off = (i === 0 ? -1 : 1) * (markR(other, s) + PT) * 0.9;
          }
          marks.push({ g, s, x: shape.x + off, y: shape.y, r: markR(g, s) });
        });
      });
      // Big circles first so small ones stay visible; "<5" rings on top of everything
      marks.sort((a, b) => (a.s[a.g.id] === null) - (b.s[b.g.id] === null) || b.r - a.r);
      const top3 = Object.fromEntries(active.map(g => [g.id, map.states.filter(s => s[g.id] >= Math.max(min, 10))   // numbers only in circles big enough to hold them
        .sort((a, b) => b[g.id] - a[g.id]).slice(0, 3).map(s => s.name)]));
      marks.forEach(m => {
        const hidden = m.s[m.g.id] === null;
        el("circle", {
          cx: m.x, cy: m.y, r: m.r, "data-name": m.s.name, class: hidden ? "small" : "dot",
          fill: m.g.color, "fill-opacity": hidden ? 1 : 0.7,
          stroke: C.surface, "stroke-width": hidden ? 1 : 1.6,
        }, marksG);
        if (!hidden && top3[m.g.id].includes(m.s.name)) {
          el("text", {
            x: m.x, y: m.y, class: "count", "text-anchor": "middle", "dominant-baseline": "central",
            fill: textOn(m.g.color, C.surface, C.ink), "data-name": m.s.name,
          }, labelsG).textContent = fmt(m.s[m.g.id]);
        }
      });

      // State codes: above the circle(s), or as in the PNG settings (callouts for small Northeast states)
      geo.states.forEach(shape => {
        const s = byName[shape.name];
        if (!shape.code) return;
        const cls = "code" + (partners.has(shape.name) ? " partner" : "");
        const call = map.labels.callouts[shape.code];
        if (call) {
          const lx = shape.x + call[0] * PT, ly = shape.y - call[1] * PT;
          const len = Math.hypot(lx - shape.x, ly - shape.y) || 1;
          const back = 11 / len;                 // stop the line just short of the text
          el("line", {
            x1: shape.x, y1: shape.y, x2: lx - (lx - shape.x) * back, y2: ly - (ly - shape.y) * back,
            class: "callout", stroke: C.ink_secondary, "stroke-width": 1,
          }, labelsG);
          el("text", { x: lx, y: ly, class: cls + " is-callout", "text-anchor": "middle", "dominant-baseline": "central" },
            labelsG).textContent = shape.code;
          return;
        }
        const r = Math.max(0, ...active.map(g => (s ? markR(g, s) : 0)));
        const gap = 4 * PT;
        const place = map.labels.place[shape.code] || "above";
        const spec = {
          above: [0, -(r + gap), "middle", r ? "auto" : "central"],
          below: [0, r + gap, "middle", "hanging"],
          right: [r + 3 * PT, 0, "start", "central"],
          left: [-(r + 3 * PT), 0, "end", "central"],
        }[place];
        el("text", {
          x: shape.x + spec[0], y: shape.y + spec[1], class: cls, "text-anchor": spec[2], "dominant-baseline": spec[3],
        }, labelsG).textContent = shape.code;
      });
    }

    // ---- tooltip ----
    const tip = root.querySelector(".map-tip");
    const live = root.querySelector("[aria-live]");
    let pinned = null;

    function showTip(name, clientX, clientY) {
      const s = byName[name];
      if (!s) return hideTip();
      tip.replaceChildren();
      const strong = document.createElement("strong");
      strong.textContent = name;
      tip.append(strong, ": " + stateText(name, false).slice(name.length + 2));
      tip.hidden = false;
      focusOutline.setAttribute("d", pathOf[name] ? pathOf[name].getAttribute("d") : "");
      if (clientX === undefined) {               // keyboard or tap: anchor on the state's label point
        const shape = geo.states.find(x => x.name === name);
        const pt = svg.createSVGPoint();
        pt.x = shape.x; pt.y = shape.y;
        const p = pt.matrixTransform(svg.getScreenCTM());
        clientX = p.x; clientY = p.y;
      }
      const box = stage.getBoundingClientRect();
      const x = clientX - box.left, y = clientY - box.top;
      const w = tip.offsetWidth, h = tip.offsetHeight;
      tip.style.left = Math.min(Math.max(4, x - w / 2), box.width - w - 4) + "px";
      tip.style.top = (y - h - 14 >= 0 ? y - h - 14 : y + 16) + "px";
    }
    function hideTip() {
      tip.hidden = true;
      focusOutline.setAttribute("d", "");
    }
    const nameAt = target => (target && target.closest ? target.closest("[data-name]") : null)?.dataset.name;

    svg.addEventListener("pointermove", e => {
      if (e.pointerType !== "mouse" || pinned) return;
      const name = nameAt(e.target);
      name ? showTip(name, e.clientX, e.clientY) : hideTip();
    });
    svg.addEventListener("pointerleave", () => { if (!pinned && !svg.contains(document.activeElement)) hideTip(); });
    svg.addEventListener("click", e => {
      const name = nameAt(e.target);
      pinned = name && name !== pinned ? name : null;
      pinned ? showTip(pinned) : hideTip();
    });
    document.addEventListener("click", e => {
      if (pinned && !svg.contains(e.target)) { pinned = null; hideTip(); }
    });

    // Keyboard: one tab stop for the whole map (roving tabindex), arrows move A-Z, Enter/Space pins
    const order = shapes.map(s => s.name);
    statesG.addEventListener("focusin", e => {
      const name = nameAt(e.target);
      if (!name) return;
      order.forEach(n => pathOf[n].setAttribute("tabindex", n === name ? "0" : "-1"));
      showTip(name);
    });
    statesG.addEventListener("focusout", () => { if (!pinned) hideTip(); });
    statesG.addEventListener("keydown", e => {
      const name = nameAt(e.target);
      const i = order.indexOf(name);
      const next = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1,
        Home: 0, End: order.length - 1 }[e.key];
      if (next !== undefined) {
        e.preventDefault();
        pathOf[order[(next + order.length) % order.length]].focus();
      } else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        pinned = pinned === name ? null : name;
        showTip(name);
      }
    });
    root.addEventListener("keydown", e => {
      if (e.key === "Escape") { pinned = null; hideTip(); }
    });

    // ---- Residents / Service providers / All ----
    const buttons = root.querySelectorAll(".map-toggle button");
    function setMode(next, announce) {
      mode = next;
      buttons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
      draw();
      if (pinned) showTip(pinned);
      if (announce) {
        live.textContent = "Showing " + (mode === "both" ? "residents and providers" :
          groups.find(g => g.id === mode).unit) + " on the map and in the results below.";
      }
      // Tell the rest of the page, so js/survey-results.js can filter the charts the same way.
      // detail.mode is "both" or a group id ("resident", "service_provider").
      figure.dispatchEvent(new CustomEvent("statemap:mode", { bubbles: true, detail: { mode } }));
    }
    buttons.forEach(b => b.addEventListener("click", () => setMode(b.dataset.mode, true)));
    setMode("both", false);

    // Swap the PNG for the interactive map only now that everything is built
    const img = figure.querySelector("img");
    (figure.querySelector("figcaption") || figure.firstChild).after(root);
    if (img) img.hidden = true;

    // The size key follows the map's scale; drawn twice because its own width changes the map's
    drawKey();
    drawKey();
    if (window.ResizeObserver) {
      let lastWidth = 0;
      new ResizeObserver(entries => {
        const width = Math.round(entries[0].contentRect.width);
        if (width === lastWidth) return;
        lastWidth = width;
        // Redraw on the next frame: changing the layout inside the observer callback makes the
        // browser report a "ResizeObserver loop" error
        requestAnimationFrame(() => { drawKey(); drawKey(); });
      }).observe(root);
    }
    return root;
  }

  return { mount };
})();
