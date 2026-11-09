/* =====================================================
   survey-results.js  -  builds survey-results.html from content/survey_results.json
   Load this BEFORE js/main.js: main.js loads the header/footer (site.json) and then
   calls the builder listed in PAGE_SECTIONS below.

   survey_results.json has two parts:
     - the page text (menu, hero, the Overview number labels, topic titles): edit it by hand
     - "generated": figures and counts written by py/analyze_survey.py (do not edit; rerun python main.py)
   Each figure has a "section" (overview, needs, ...) that decides under which topic it appears.
   ===================================================== */

function renderSurveyResults(page) {
  if (page.pageTitle) document.title = page.pageTitle;
  const gen = page.generated || { figures: [], respondents: [] };
  const figures = gen.figures || [];

  // This page's own menu (Overview, Respondents, Needs ...) replaces the main page menu
  if (page.nav) {
    document.getElementById("siteNav").innerHTML = page.nav
      .map(item => '<a href="#' + esc(item.target) + '">' + esc(item.label) + "</a>").join("");
  }

  // Overview: same gold hero as the main page (renderHero is in js/main.js)
  if (page.hero) renderHero(page.hero);

  // One figure: image, caption, and a fold-out table with the same numbers (for screen readers and checking)
  function figureHTML(f) {
    const t = f.table;
    const table = t ? '<details class="figure-data"><summary>' + esc(page.tableLabel || "Show the numbers") + "</summary>" +
      '<div class="table-wrap"><table><thead><tr>' + t.columns.map(c => "<th>" + esc(c) + "</th>").join("") +
      "</tr></thead><tbody>" +
      t.rows.map(r => "<tr>" + r.map((v, i) => (i === 0 ? "<th scope=\"row\">" : "<td>") + esc(v) +
        (i === 0 ? "</th>" : "</td>")).join("") + "</tr>").join("") +
      "</tbody></table></div></details>" : "";
    return '<figure class="result chart' + (f.wide ? " wide" : "") + '" id="' + esc(f.id) + '"' +
      ' data-groups="' + esc((f.groups || []).join(" ")) + '" data-views="' + esc((f.views || []).join(" ")) + '">' +
      "<figcaption><strong>" + esc(f.title) + "</strong></figcaption>" +
      '<img src="' + esc(withVersion(f.image, gen)) + '" alt="' + esc(f.alt) + '" loading="lazy">' +
      (f.caption ? '<p class="small chart-caption">' + esc(f.caption) + "</p>" : "") + table + "</figure>";
  }

  // Top of the Overview section: three numbers (states, residents, providers) on the plain page.
  // The numbers come from "generated.summary", written by py/analyze_survey.py (never typed by hand);
  // only the words come from "summary" in the JSON.
  const num = value => (typeof value === "number" ? value.toLocaleString("en-US") : String(value ?? ""));
  function overviewIntro() {
    const s = page.summary;
    if (!s || !gen.summary) return "";
    return '<ul class="glance-list">' +
      s.items.map(item =>
        '<li><span class="glance-value">' + esc(num(gen.summary[item.value])) + "</span>" +
        '<span class="glance-label">' + esc(item.label) + "</span>" +
        '<span class="glance-text">' + esc(item.text) + "</span></li>").join("") +
      "</ul>";
  }

  // " Last updated: November 4, 2026" after a section's intro, when the section has an "updatedLabel".
  // The date is when py/analyze_survey.py last generated the figures (generated.updated), so it
  // changes by itself every time  python main.py  runs.
  function updatedText(s) {
    if (!s.updatedLabel || !gen.updated) return "";
    const [y, m, d] = gen.updated.split("-").map(Number);
    const date = new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });
    return " " + esc(s.updatedLabel) + " " + '<time datetime="' + esc(gen.updated) + '">' + esc(date) + "</time>";
  }

  // One full-width section per topic, alternating white and grey like the main page.
  // Overview is always shown (it has the summary even before any figure exists).
  const topics = (page.sections || []).filter(s => s.id === "overview" || figures.some(f => f.section === s.id));
  box("surveyResults").innerHTML = topics.length === 0
    ? '<section class="section"><div class="container"><div class="placeholder">' +
      "No figures yet. Run  python main.py  to generate them.</div></div></section>"
    : topics.map((s, i) =>
        '<section class="section' + (i % 2 ? " alt" : "") + '" id="' + esc(s.id) + '"><div class="container">' +
          "<h2>" + esc(s.title) + "</h2>" +
          (s.intro || s.updatedLabel ? '<p class="topic-intro">' + esc(s.intro || "") + updatedText(s) + "</p>" : "") +
          (s.id === "overview" ? overviewIntro() : "") +
          '<div class="grid two">' + figures.filter(f => f.section === s.id).map(figureHTML).join("") + "</div>" +
        "</div></section>"
      ).join("");

  // The map's Residents / Service providers / All buttons also filter the charts below (event from js/state-map.js).
  if (!renderSurveyResults.listening) {
    document.addEventListener("statemap:mode", event => filterByGroup(event.detail.mode));
    renderSurveyResults.listening = true;
  }

  // Figures with a "map" entry get the interactive map (js/state-map.js) in place of their PNG.
  // If the map cannot be built, the PNG simply stays.
  figures.filter(f => f.map).forEach(f => {
    const figure = document.getElementById(f.id);
    if (!figure || typeof StateMap === "undefined") return;
    StateMap.mount(figure, f.map).catch(error =>
      console.warn("Interactive map not available, showing the image instead.", error));
  });
}

/*
  Shows the charts for one group ("resident" or "service_provider"), or for everyone ("both").
  - Each chart lists the buttons it belongs to in data-views (from "views" in survey_results.json):
    a one-group chart has its group and "both"; a comparison topic has three charts, the combined one
    under "both" only and a one-group version under each group.
  - The map itself (it has the buttons) always stays.
  - A topic left with no charts is hidden, with its menu link; Overview always stays.
  - Sections are re-striped white/grey so two grey sections never touch.
*/
function filterByGroup(mode) {
  document.querySelectorAll("#surveyResults figure.chart").forEach(fig => {
    const views = (fig.dataset.views || "").split(" ").filter(Boolean);
    const groups = (fig.dataset.groups || "").split(" ").filter(Boolean);
    const keep = fig.querySelector(".state-map") ||
      (views.length ? views.includes(mode) : mode === "both" || (groups.length === 1 && groups[0] === mode));
    fig.hidden = !keep;
  });
  const sections = document.querySelectorAll("#surveyResults section.section");
  let visible = 0;
  sections.forEach(sec => {
    const charts = sec.querySelectorAll("figure.chart");
    const show = sec.id === "overview" || charts.length === 0 || [...charts].some(c => !c.hidden);
    sec.hidden = !show;
    const link = document.querySelector('#siteNav a[href="#' + sec.id + '"]');
    if (link) link.hidden = !show;
    if (show) sec.classList.toggle("alt", visible++ % 2 === 1);
  });
}

// Picked up by the SECTIONS list in js/main.js
const PAGE_SECTIONS = [
  { file: "survey_results", build: renderSurveyResults, sectionId: "surveyResults" }
];
