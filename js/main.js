/* =====================================================
   main.js  -  reads the files in content/ and builds the page
   You normally do NOT need to edit this file to change text or links.
   Edit the JSON files in content/ instead.
   ===================================================== */

const CONTENT_DIR = "content/";

// Other pages (e.g. survey-results.html) set data-home="index.html" on <body>,
// so the menu links go back to the sections of the main page
const HOME_PAGE = document.body.dataset.home || "";

/* ---------- Helpers ---------- */

// Makes text safe to put inside HTML (so a "<" in your text cannot break the page)
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, ch =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

// Like esc(), but also turns [link text](https://...) in a JSON text into a link that opens in a new tab
function escWithLinks(value) {
  return esc(value).replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener">$1</a>');
}

// Downloads one JSON file from content/ and turns it into a JavaScript object
async function loadJSON(name) {
  const response = await fetch(CONTENT_DIR + name + ".json", { cache: "no-cache" });
  if (!response.ok) throw new Error(name + ".json could not be loaded (status " + response.status + ")");
  return response.json();
}

// Links that start with http open in a new tab, and so does any link with "newTab": true in its JSON;
// "#section" links stay on the page
function opensNewTab(href, newTab) {
  return Boolean(newTab) || /^https?:/i.test(href);
}

function linkAttrs(href, newTab) {
  return opensNewTab(href, newTab) ? ' target="_blank" rel="noopener"' : "";
}

// A button link ({label, href, style, newTab} in the JSON). Buttons that open a new tab get a ↗ arrow.
function buttonHTML(b) {
  return '<a class="btn btn-' + esc(b.style || "primary") + '" href="' + esc(b.href) + '"' + linkAttrs(b.href, b.newTab) + ">" +
    esc(b.label) + (opensNewTab(b.href, b.newTab) ? ' <span aria-hidden="true">↗</span>' : "") + "</a>";
}

// The empty box inside a section (see data-fill in index.html)
function box(sectionId) {
  return document.querySelector("#" + sectionId + " [data-fill]");
}

/* ---------- Section builders: one per content file ---------- */

function renderSite(site) {
  if (site.pageTitle) document.title = site.pageTitle;

  // Header brand: logo image if you set one, otherwise the text name
  const logo = site.brand.logo
    ? '<img class="brand-logo" src="' + esc(site.brand.logo) + '" alt="' + esc(site.brand.name) + ' logo">'
    : '<span class="brand-mark">' + esc(site.brand.name) + "</span>";
  // The small subtitle is optional: leave "subtitle" empty in site.json to show only the logo
  document.getElementById("brand").innerHTML =
    logo + (site.brand.subtitle ? '<span class="brand-sub">' + esc(site.brand.subtitle) + "</span>" : "");

  // Where the logo/brand links to: brand.url in site.json (empty = scroll to top of this page)
  const brandLink = document.getElementById("brand");
  brandLink.href = site.brand.url || "#top";
  brandLink.title = site.brand.url ? "Go to the main TRAVELS website" : "";
  if (site.brand.url && site.brand.newTab) {
    brandLink.target = "_blank";
    brandLink.rel = "noopener";
  }

  // Optional second logo next to the first (brand.partnerLogo in site.json, e.g. UWM), with its own link.
  // It is a separate link because a link cannot sit inside the brand link.
  const oldPartner = document.querySelector(".brand-partner");
  if (oldPartner) oldPartner.remove();
  const p = site.brand.partnerLogo;
  if (p && p.src) {
    const partner = document.createElement(p.href ? "a" : "span");
    partner.className = "brand-partner";
    if (p.href) {
      partner.href = p.href;
      if (p.newTab) { partner.target = "_blank"; partner.rel = "noopener"; }
    }
    const img = document.createElement("img");
    img.src = p.src;
    img.alt = p.alt || "";
    partner.appendChild(img);
    brandLink.after(partner);
  }

  // With a logo, the header turns white so a colored logo stays visible (see .logo-header in style.css)
  document.querySelector(".site-header").classList.toggle("logo-header", Boolean(site.brand.logo));

  // Navigation links
  document.getElementById("siteNav").innerHTML = site.nav
    .map(item => '<a href="' + esc(HOME_PAGE) + "#" + esc(item.target) + '">' + esc(item.label) + "</a>")
    .join("");

  // Hero (big title area): the main page uses site.json; other pages fill their own hero
  const h = site.hero;
  if (box("hero") && !HOME_PAGE) renderHero(h);
  renderFooter(site.footer);
}

function renderHero(h) {
  // Optional decorative picture behind the hero text: hero.background in site.json (leave "" for none)
  const heroSection = document.getElementById("hero");
  const oldArt = heroSection.querySelector(".hero-art");
  if (oldArt) oldArt.remove();
  if (h.background) {
    const art = document.createElement("img");
    art.className = "hero-art";
    art.src = h.background;
    art.alt = "";                     // decorative: screen readers skip it
    art.setAttribute("aria-hidden", "true");
    heroSection.prepend(art);
  }
  box("hero").innerHTML =
    '<p class="eyebrow">' + esc(h.eyebrow) + "</p>" +
    "<h1>" + esc(h.title) + "</h1>" +
    '<p class="lead">' + esc(h.lead) + "</p>" +
    (h.text ? '<p class="hero-text">' + esc(h.text) + "</p>" : "") +   // optional second paragraph
    '<div class="button-row">' +
      h.buttons.map(b =>
        buttonHTML(b)
      ).join("") +
    "</div>";
}

function renderFooter(f) {
  const logos = (f.logos || []).map(l =>
    '<a href="' + esc(l.href) + '" target="_blank" rel="noopener">' +
    '<img src="' + esc(l.src) + '" alt="' + esc(l.alt) + '"' + (l.height ? ' style="height:' + Number(l.height) + 'px"' : "") + '></a>'
  ).join("");
  document.getElementById("footerContent").innerHTML =
    (logos ? '<div class="footer-logos">' + logos + "</div>" : "") +
    "<p>" + esc(f.before) +
    '<a href="' + esc(f.linkUrl) + '" target="_blank" rel="noopener">' + esc(f.linkLabel) + "</a>" +
    esc(f.after) + "</p>" +
    '<p class="small">© ' + new Date().getFullYear() + " " + esc(f.copyright) + "</p>" +
    // Privacy note about the visitor count; the link is shown only when "linkUrl" is filled in content/site.json
    (f.privacy && f.privacy.text ? '<p class="small">' + esc(f.privacy.text) +
      (f.privacy.linkUrl ? ' <a href="' + esc(f.privacy.linkUrl) + '" target="_blank" rel="noopener">' +
        esc(f.privacy.linkLabel || "Privacy statement") + "</a>" : "") + "</p>" : "") +
    (f.visitors && f.visitors.url ? '<p class="small visit-count" id="visitCount" hidden></p>' : "");
  if (f.visitors && f.visitors.url) showVisitCount(f.visitors);
}

// Total visits from GoatCounter ("Allow adding visitor counts on your website" must be on in its settings).
// The line stays hidden if the count cannot be loaded (setting off, offline, or the page opened from disk).
function showVisitCount(v) {
  if (location.protocol === "file:") return;
  fetch(v.url)
    .then(r => r.ok ? r.json() : Promise.reject(r.status))
    .then(d => {
      const el = document.getElementById("visitCount");
      if (!el || d.count == null) return;
      el.textContent = (v.label ? v.label + " " : "") + String(d.count).trim();
      el.hidden = false;
    })
    .catch(() => {});
}

// Picks a column layout that fits the number of cards (see .grid.two/.three/.four in style.css)
function gridClass(count) {
  return count === 2 ? "two" : count === 4 ? "four" : "three";
}

function renderAbout(about) {
  const sv = about.services;
  box("about").innerHTML =
    "<h2>" + esc(about.title) + "</h2>" +
    about.paragraphs.map(p => "<p>" + escWithLinks(p) + "</p>").join("") +
    '<div class="grid ' + gridClass(about.tasks.length) + '">' +
      about.tasks.map(t =>
        '<article class="card"><h3>' + esc(t.title) + "</h3><p>" + esc(t.text) + "</p></article>"
      ).join("") +
    "</div>" +
    (sv ? '<p class="services-intro">' + esc(sv.intro) + "</p>" +
      '<div class="grid four">' +
        sv.items.map(s =>
          '<article class="card"><h3>' + esc(s.name) + "</h3><p>" + esc(s.text) + "</p></article>"
        ).join("") +
      "</div>" : "");
}

// Progress timeline: each step has a status ("Completed", "In progress", "Planned") shown as a colored badge
function renderProgress(progress) {
  box("progress").innerHTML =
    "<h2>" + esc(progress.title) + "</h2>" +
    (progress.intro ? "<p>" + esc(progress.intro) + "</p>" : "") +
    (progress.asOf ? '<p class="small">' + esc(progress.asOf) + "</p>" : "") +
    '<ol class="timeline">' +
      progress.steps.map(s =>
        '<li class="step step-' + esc(s.status.toLowerCase().replace(/\s+/g, "-")) + '">' +
          '<span class="badge">' + esc(s.status) + "</span>" +
          "<div><strong>" + esc(s.name) + "</strong>" +
          (s.note ? '<br><span class="small">' + esc(s.note) + "</span>" : "") + "</div></li>"
      ).join("") +
    "</ol>";
}

function renderSurveys(cfg) {
  box("survey").innerHTML =
    "<h2>" + esc(cfg.title) + "</h2>" +
    "<p>" + esc(cfg.intro) + (cfg.consentNote ? " <strong>" + esc(cfg.consentNote) + "</strong>" : "") + "</p>" +
    '<div class="survey-tabs" role="tablist" aria-label="Choose your survey">' +
      cfg.tabs.map(t =>
        '<button type="button" role="tab" class="survey-tab" id="tab-' + esc(t.key) + '" data-survey="' +
        esc(t.key) + '" aria-selected="false" aria-controls="surveyBox">' + esc(t.label) + "</button>"
      ).join("") +
    "</div>" +
    '<p id="surveyDescription" class="small survey-description"></p>' +
    // "Open the survey in a new tab" sits above the embedded survey, so it is seen before scrolling past it
    '<div class="survey-fallback">' +
      '<span class="small">' + esc(cfg.fallbackText) + "</span> " +
      '<a id="surveyFallback" class="btn btn-ghost" href="#" target="_blank" rel="noopener">' +
      esc(cfg.fallbackLinkLabel) + " ↗</a></div>" +
    '<div id="surveyBox" class="survey-box" role="tabpanel" aria-live="polite"></div>';

  const surveyBox = document.getElementById("surveyBox");
  const fallback = document.getElementById("surveyFallback");
  const description = document.getElementById("surveyDescription");
  const tabs = Array.from(document.querySelectorAll(".survey-tab"));

  // Only the SELECTED survey is loaded into an <iframe>; the other is not opened at all.
  function show(key) {
    const survey = cfg.tabs.find(t => t.key === key);
    if (!survey) return;
    tabs.forEach(tab => {
      const active = tab.dataset.survey === key;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    description.textContent = survey.description || "";
    surveyBox.setAttribute("aria-labelledby", "tab-" + key);

    if (!survey.url) {
      surveyBox.innerHTML = '<div class="survey-message">' + esc(cfg.comingSoon) + "</div>";
      fallback.removeAttribute("href");
      return;
    }
    const frame = document.createElement("iframe");
    frame.src = survey.url;
    frame.title = survey.label + " survey";
    surveyBox.innerHTML = "";
    surveyBox.appendChild(frame);
    fallback.href = survey.url;
  }

  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => show(tab.dataset.survey));
    tab.addEventListener("keydown", event => {   // Left/Right arrows move between tabs
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      const step = event.key === "ArrowRight" ? 1 : tabs.length - 1;
      const next = tabs[(i + step) % tabs.length];
      next.focus();
      show(next.dataset.survey);
    });
  });

  show(cfg.defaultTab || (cfg.tabs[0] && cfg.tabs[0].key));
}

// Adds the version stamp that python main.py writes ("generated.version") to an image address,
// e.g. chart.png?v=20261109112700, so browsers fetch the new picture instead of an old cached copy
function withVersion(src, generated) {
  const v = generated && generated.version;
  return v ? src + (src.includes("?") ? "&" : "?") + "v=" + encodeURIComponent(v) : src;
}

function renderResults(results) {
  const items = results.items || [];
  box("results").innerHTML =
    "<h2>" + esc(results.title) + "</h2>" +
    (results.intro ? "<p>" + esc(results.intro) + "</p>" : "") +
    (items.length === 0
      ? '<div class="placeholder">' + esc(results.emptyMessage) + "</div>"
      : '<div class="grid two">' + items.map(item =>
          "<figure class=\"result\">" +
            '<img src="' + esc(withVersion(item.image, results.generated)) + '" alt="' + esc(item.alt) + '">' +
            "<figcaption><strong>" + esc(item.title) + "</strong>" +
              (item.caption ? "<br>" + esc(item.caption) + "" : "") + "</figcaption>" +   // caption is optional
          "</figure>"
        ).join("") + "</div>") +
    // Button to survey-results.html (detailsLink in results.json; leave href empty to hide it)
    (results.detailsLink && results.detailsLink.href
      ? '<p class="results-more">' + buttonHTML(results.detailsLink) + "</p>"
      : "");
}

// Team: one block per institution ("groups" in team.json), each with a row of people.
// Each person: name (links to their profile, same tab) and title lines; an optional round photo above.
// At most four people per row on desktop; more people wrap onto the next row (see .people in style.css).
function renderTeam(team) {
  // A photo is optional ("photo" in team.json); without one the card is just text
  const person = p =>
    '<li class="person">' +
      (p.photo ? '<img class="headshot" src="' + esc(p.photo) + '" alt="" loading="lazy">' : "") +   // name is below
      '<h4 class="person-name">' +
        (p.profile ? '<a href="' + esc(p.profile) + '">' + esc(p.name) + "</a>" : esc(p.name)) +   // same tab
      "</h4>" +
      // "title" can be one text or a list (several titles, one per line)
      [].concat(p.title || []).map(t => '<p class="person-title">' + esc(t) + "</p>").join("") +
    "</li>";

  // One email button for the whole team (emailButton in team.json): a new message to every listed
  // address, in the visitor's default email app. Addresses are not shown as text on the page.
  const everyone = (team.groups || []).flatMap(g => g.people).filter(p => p.email);
  const eb = team.emailButton;
  const emailButton = eb && everyone.length
    ? '<div class="team-email"><a class="email-button" href="mailto:' +
        everyone.map(p => encodeURIComponent(p.email).replace(/%40/g, "@")).join(",") + '"' +
        ' title="' + esc(eb.label) + '" aria-label="' + esc(eb.label + ": " +
          everyone.map(p => p.name.split(",")[0]).join(", ")) + '">' +
        '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" focusable="false">' +
          '<path fill="currentColor" d="M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zm0 2v.4l8 5.1 ' +
          '8-5.1V7H4zm16 2.8-7.5 4.8a1 1 0 0 1-1 0L4 9.8V17h16V9.8z"/></svg></a></div>'
    : "";

  box("team").innerHTML =
    "<h2>" + esc(team.title) + "</h2>" +
    (team.groups || []).map(g =>
      '<div class="team-group">' +
        (g.institution ? "<h3>" + esc(g.institution) + "</h3>" : "") +
        '<ul class="people">' + g.people.map(person).join("") + "</ul>" +
      "</div>"
    ).join("") +
    emailButton;
}

/* ---------- Page start ---------- */

// Which content file fills which section, and which function builds it
// A page lists only the sections it has: survey-results.html adds its own via PAGE_SECTIONS
// (defined in js/survey-results.js, which is loaded before this file)
const SECTIONS = [
  { file: "site",     build: renderSite,     sectionId: "hero" },
  { file: "about",    build: renderAbout,    sectionId: "about" },
  { file: "progress", build: renderProgress, sectionId: "progress" },
  { file: "surveys",  build: renderSurveys,  sectionId: "survey" },
  { file: "results",  build: renderResults,  sectionId: "results" },
  { file: "team",     build: renderTeam,     sectionId: "team" }
].concat(typeof PAGE_SECTIONS !== "undefined" ? PAGE_SECTIONS : [])
 .filter(s => s.file === "site" || box(s.sectionId));

function showWarning(message) {
  const warning = document.getElementById("loadWarning");
  warning.hidden = false;
  warning.textContent = message;
}

// Mobile menu: the Menu button shows/hides the links (links are created by renderSite,
// so we listen on the nav box itself)
function setupMenu() {
  const button = document.getElementById("menuToggle");
  const nav = document.getElementById("siteNav");
  button.addEventListener("click", () => {
    const isOpen = nav.classList.toggle("open");
    button.setAttribute("aria-expanded", String(isOpen));
  });
  nav.addEventListener("click", event => {
    if (event.target.tagName === "A") {
      nav.classList.remove("open");
      button.setAttribute("aria-expanded", "false");
    }
  });
}

/* ---------- Smooth scrolling ----------
   We animate the scroll ourselves, so it looks the same in every browser and does not
   depend on the computer's animation settings. */
const RESPECT_REDUCED_MOTION = true;   // true = people who turned animations off in their system get an instant jump
let scrollFrame = null;                // id of the running animation, so we can stop it

function stopScrollAnimation() {
  if (scrollFrame !== null) {
    cancelAnimationFrame(scrollFrame);
    scrollFrame = null;
  }
}

function animateScrollTo(targetY) {
  stopScrollAnimation();
  const startY = window.scrollY;
  const distance = targetY - startY;
  const reduce = RESPECT_REDUCED_MOTION && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduce || Math.abs(distance) < 2) {
    if (reduce) console.info("Smooth scrolling skipped: this computer is set to 'reduce motion' (see RESPECT_REDUCED_MOTION in js/main.js).");
    window.scrollTo(0, targetY);
    return;
  }
  const duration = Math.min(2200, Math.max(700, Math.abs(distance) * 0.6));    // farther = longer (milliseconds)
  const startTime = performance.now();
  function step(now) {
    const p = Math.min(1, (now - startTime) / duration);
    const eased = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;         // gentle start, steady middle, gentle stop
    window.scrollTo(0, startY + distance * eased);
    scrollFrame = p < 1 ? requestAnimationFrame(step) : null;
  }
  scrollFrame = requestAnimationFrame(step);
}

// Page position of a section, just below the sticky header
function sectionTop(target) {
  const header = document.querySelector(".site-header");
  return Math.max(0, target.getBoundingClientRect().top + window.scrollY - (header ? header.offsetHeight : 0));
}

// Any link that points to a place on this page (#about, #survey, #top ...) scrolls smoothly,
// and stops just below the sticky header instead of hiding the section title behind it
function setupSmoothScroll() {
  document.addEventListener("click", event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link) return;
    const id = link.getAttribute("href").slice(1);
    if (!id) return;
    const target = id === "top" ? null : document.getElementById(id);
    if (id !== "top" && !target) return;
    event.preventDefault();
    animateScrollTo(target ? sectionTop(target) : 0);
    try { history.pushState(null, "", "#" + id); } catch (e) { /* not important */ }
  });
  // If the visitor grabs the scroll wheel, a finger, or a key mid-animation, let them take over
  ["wheel", "touchstart", "keydown"].forEach(name =>
    window.addEventListener(name, stopScrollAnimation, { passive: true }));
}

// "Back to top" button: fixed in the corner (see .to-top in style.css)
function setupToTop() {
  const button = document.getElementById("toTop");
  if (!button) return;
  const SHOW_AFTER = 100;   // pixels scrolled before the button appears: 0 = always visible, 400 = only after scrolling down
  function update() { button.hidden = window.scrollY < SHOW_AFTER; }
  window.addEventListener("scroll", update, { passive: true });
  button.addEventListener("click", () => animateScrollTo(0));
  update();
}

document.addEventListener("DOMContentLoaded", async () => {
  setupMenu();
  setupSmoothScroll();
  setupToTop();

  // Opening index.html by double-click (file://) blocks fetch(); explain instead of showing blanks
  if (location.protocol === "file:") {
    showWarning("This page loads its text from the content/ folder, which browsers block when a file is opened by double-click. " +
      "Run a local server instead: open a terminal in this folder, run  python -m http.server  and visit http://localhost:8000");
    return;
  }

  // Load every content file at once; one failing file does not stop the others
  const results = await Promise.allSettled(SECTIONS.map(s => loadJSON(s.file)));
  results.forEach((result, i) => {
    const section = SECTIONS[i];
    try {
      if (result.status === "rejected") throw result.reason;
      section.build(result.value);
    } catch (error) {
      console.error(error);
      const target = box(section.sectionId);
      if (target) {
        target.innerHTML = '<div class="placeholder">This section could not load (content/' + section.file +
          ".json). Check that file for a typo such as a missing comma or quote.</div>";
      }
      showWarning("Part of the page could not load. Open the browser console (F12) for details.");
    }
  });

  // Arriving from another page with a #section in the link (e.g. index.html#survey from the results page):
  // the browser tried to jump there before the sections were filled, so jump again now. Wait for the
  // figures above it to load first (at most 3 seconds), because they push the section down.
  const target = location.hash.length > 1 && document.getElementById(location.hash.slice(1));
  if (target) {
    const pending = Array.from(document.images).filter(img => !img.complete)
      .map(img => new Promise(done => { img.addEventListener("load", done); img.addEventListener("error", done); }));
    await Promise.race([Promise.all(pending), new Promise(done => setTimeout(done, 3000))]);
    window.scrollTo(0, sectionTop(target));
  }
});