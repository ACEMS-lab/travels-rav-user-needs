"""
analyze_survey.py  -  aggregated tables and figures for the survey results page.

Called from main.py:
    analyze_survey(resident_response, service_provider_response, config)

Writes:
    content/images/charts/*.png        one figure per entry in SETTINGS["charts"]
    content/survey_results.json        only its "generated" part; the page text you edit by hand is kept

Only aggregated numbers leave this file. Categories with fewer than SETTINGS["min_cell"] responses
are combined into "Other" or hidden, and free-text columns are never read.

What to report is chosen in SETTINGS["charts"]. Each entry names a question and how to count it:
    single   one answer per person              -> share choosing each answer
    multi    "select all that apply"            -> share selecting each option
    grid     a matrix such as Q10_1..Q10_12     -> share giving one of the "top" answers, per item
    compare  the same topic in both surveys     -> residents and providers side by side
    states   respondents by state               -> counts per state, by group (residents by reported ZIP,
                                                   providers by approximate internet location)
"""
import copy
import json
import re
import textwrap
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")                      # draw to memory, no window needed
import matplotlib.patches
import matplotlib.pyplot as plt
from matplotlib.patheffects import withStroke

from py.load_responses import CHOICE_TEXT_CHECK, check_choice_text
# Cleaning is shared with the main page (py/generate_animation.py), so both count the same people.
# eligible_residents is re-exported here for older imports.
from py.appendix import write_appendix
from py.clean import ELIGIBILITY, MIN_CELL, clean_responses, eligible_residents  # noqa: F401
from py.generate_animation import (SETTINGS as MAP_SETTINGS, assign_states, build_map, ensure_geojson,
                                   filter_responses, load_polygons, merge, resolve)

ROOT = Path(__file__).resolve().parent.parent

STATE_CODES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC", "Florida": "FL", "Georgia": "GA",
    "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS",
    "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA",
    "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS", "Missouri": "MO", "Montana": "MT",
    "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM",
    "New York": "NY", "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
    "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
    "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA",
    "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
}

LIKERT_IMPORTANCE = ["Not important", "Slightly important", "Moderately important", "Very important", "Essential"]
LIKERT_WILLING = ["Very unwilling", "Unwilling", "Neither willing nor unwilling", "Willing", "Very willing"]
LIKERT_CONCERN = ["Not concerned", "Slightly concerned", "Moderately concerned", "Very concerned",
                  "Extremely concerned"]

SETTINGS = {
    # Same response filter as the map, so every number on the site uses the same rows
    "filter": MAP_SETTINGS["filter"],

    # Resident screening questions. Rows answering "No" are not counted.
    "eligibility": ELIGIBILITY,       # resident screening questions, see py/clean.py

    # Time to complete: about 320 "finished" residents left at the screening questions in under a minute,
    # so only people who answered this question are timed (None = time everyone)
    "completion_time": {"answered": {"resident": "Q4", "service_provider": None}},

    "min_cell": MIN_CELL,   # small-group threshold, set in py/clean.py (shared with the main page)
    "min_n": 10,      # a figure is skipped when fewer people answered the question
    # "US states" at the top of the results page: None = exact (49, as in Dr. Li's report); 5 = "45+"
    "states_round_to": None,

    "groups": {"resident": "residents", "service_provider": "service providers"},

    "colors": {
        "surface": "#ffffff",
        "resident": "#1a1a1a",        # site black
        "service_provider": "#b8860b",  # darker UWM gold: plain #FEBD36 is too faint on white for a bar
        "other": "#9a9a9a",
        "ink": "#1a1a1a", "ink_secondary": "#595959", "grid": "#e6e6e6",
        "state_fill": "#f0efec", "state_edge": "#c3c2b7",
        "highlight_fill": "#f1dde0", "highlight_edge": "#a53844",   # partner states: TRAVELS logo burgundy (pale tint fill)
    },

    "figure": {"width_in": 6.4, "row_in": 0.46, "dpi": 200, "font_pt": 13, "wrap": 30, "top_states": 10,
               # Proportional-circle map: circle AREA grows with the count; "max_pt" is the diameter (points)
               # of the largest circle, shared by both panels so they can be compared
               "map": {"panel_in": 3.9, "max_pt": 34, "legend_values": [10, 50, 100],
                       # Shaded states: the partner states from the animation settings plus Wisconsin
                       "highlight": list(MAP_SETTINGS["highlight_states"]) + [MAP_SETTINGS["destination"]["state"]],
                       "highlight_label": "Project partner states",
                       "destination_pt": 6,          # size of the Milwaukee diamond (points, PNG only)
                       "small_pt": 4.5,              # diameter of the filled dot for a hidden ("<5") count
                       # Small states labeled off to the side: (x, y) offset of the label in points
                       "callouts": {"VT": (-10, 16), "NH": (4, 22), "MA": (26, 4), "RI": (24, -5),
                                    "CT": (22, -14), "NJ": (20, -4), "DE": (20, -10), "MD": (26, -18),
                                    "DC": (16, -24)},
                       # Labels go above the circle unless listed here ("below", "left" or "right")
                       "label_place": {"SC": "below", "VA": "right", "NC": "right", "KY": "left", "TN": "left"}}},

    "paths": {
        "codebook": "content/response/question_codebook.json",
        "charts_dir": "content/images/charts",
        "json": "content/survey_results.json",
        "appendix": "appendix.md",                   # cleaning and count tables, rewritten on every run
        "image_prefix": "content/images/charts/",     # how the page refers to the figures
        # State outlines for the interactive map, already projected to SVG coordinates (no survey data in it)
        "map_shapes": "content/map/us-states-svg.json",
        "map_shapes_url": "content/map/us-states-svg.json",   # how the page refers to that file
    },

    # Proposed figures. Delete, reorder or add entries here once Dr. Shi and Dr. Li have chosen.
    # "section" is the topic heading on the page (see "sections" in content/survey_results.json):
    # overview, needs, willingness, expectations, concerns. Within a topic, figures keep this order.
    # "wide": True makes a figure span the full width; the figures after it pair up in two columns.
    "charts": [
        # ---- who responded ----
        {"id": "responses-by-state", "section": "overview", "kind": "states", "wide": True,
         "title": "Respondents by state"},
        {"id": "resident-community-type", "section": "overview", "kind": "single", "survey": "resident",
         "column": "E4", "title": "Type of community residents live in",
         "order": ["Rural area or countryside", "Small town", "Suburban area", "Urban or city area"]},
        {"id": "provider-organization-type", "section": "overview", "kind": "single",
         "survey": "service_provider", "column": "Q1", "title": "Type of organization (service providers)"},

        # ---- residents ----
        {"id": "resident-trip-difficulty", "section": "needs", "kind": "single", "survey": "resident",
         "column": "Q4", "title": "How often residents have difficulty getting where they need to go",
         "order": ["Never", "Rarely", "Sometimes", "Often", "Very often"]},
        {"id": "resident-difficult-trips", "section": "needs", "kind": "multi", "survey": "resident",
         "column": "Q5", "title": "Trips that are most difficult", "exclude": ["None of above", "Other"]},
        {"id": "resident-difficulty-reasons", "section": "needs", "kind": "multi", "survey": "resident",
         "column": "Q6", "title": "Main reasons these trips are difficult", "exclude": ["Other"]},
        {"id": "resident-av-likelihood", "section": "willingness", "kind": "single", "survey": "resident",
         "column": "Q40", "title": "Likelihood of using a rural AV service",
         "order": ["Very unlikely", "Unlikely", "Neither likely nor unlikely", "Likely", "Very likely"]},
        {"id": "resident-feature-importance", "section": "expectations", "kind": "grid", "survey": "resident",
         "prefix": "Q10_", "top": ["Very important", "Essential"], "levels": LIKERT_IMPORTANCE,
         "title": "AV service features rated very important or essential"},
        {"id": "resident-willing-conditions", "section": "willingness", "kind": "grid", "survey": "resident",
         "prefix": "Q12_", "top": ["Willing", "Very willing"], "levels": LIKERT_WILLING,
         "title": "Willing or very willing to ride an AV, by condition"},
        {"id": "resident-comfort", "section": "expectations", "kind": "multi", "survey": "resident",
         "column": "Q13", "title": "What would make riding an AV more comfortable", "exclude": ["Other"]},
        {"id": "resident-concerns", "section": "concerns", "kind": "grid", "survey": "resident",
         "prefix": "Q18_", "top": ["Very concerned", "Extremely concerned"], "levels": LIKERT_CONCERN,
         "title": "Very or extremely concerned about each issue"},

        # ---- service providers ----
        {"id": "provider-challenges", "section": "needs", "kind": "multi", "survey": "service_provider",
         "column": "Q4", "title": "Biggest service delivery challenges", "exclude": ["Other"]},
        {"id": "provider-av-help", "section": "willingness", "kind": "grid", "survey": "service_provider",
         "prefix": "Q10_", "top": ["Moderately", "Very much"],
         "levels": ["Not at all", "Slightly", "Moderately", "Very much", "Not sure"],
         "title": "Where AVs could help moderately or very much"},
        {"id": "provider-pilot-requirements", "section": "expectations", "kind": "multi",
         "survey": "service_provider", "column": "Q9", "exclude": ["Other"],
         "title": "Required before considering an AV pilot"},
        {"id": "provider-integration", "section": "expectations", "kind": "single", "survey": "service_provider",
         "column": "Q12", "title": "Should AVs supplement, replace, or integrate with existing service?"},

        # ---- residents and providers side by side ----
        {"id": "compare-trip-types", "section": "needs", "kind": "compare",
         "title": "Trip types: hardest for residents vs. biggest burden for providers",
         "resident": {"kind": "multi", "column": "Q5"},
         "service_provider": {"kind": "multi", "column": "Q6"},
         # [label shown, resident answer, provider answer]
         "pairs": [["Medical", "Medical appointments", "Medical"],
                   ["Grocery / pharmacy", "Grocery/pharmacy", "Grocery/pharmacy"],
                   ["Work / employment", "Work", "Employment"],
                   ["School", "School/education", "School/youth"],
                   ["Social / government services", "Government/social services", "Social services"]],
         "measure": "Residents: share naming it a most difficult trip. Providers: share naming it a "
                    "trip type with the greatest operational burden.",
         # Single-group versions of this chart (shown when the page's Residents / Service providers button is on)
         "views": {"resident": {"title": "Trip types: hardest for residents",
                                "measure": "Share naming it a most difficult trip."},
                   "service_provider": {"title": "Trip types: biggest burden for providers",
                                        "measure": "Share naming it a trip type with the greatest operational burden."}}},
        {"id": "compare-concerns", "section": "concerns", "kind": "compare",
         "title": "Concerns about AV service",
         "resident": {"kind": "grid", "prefix": "Q18_", "top": ["Very concerned", "Extremely concerned"]},
         "service_provider": {"kind": "multi", "column": "Q11"},
         "pairs": [["Safety", "Vehicle safety", "Safety"],
                   ["Winter weather", "Winter weather operation", "Winter operations"],
                   ["Cybersecurity", "Cybersecurity/hacking", "Cybersecurity"]],
         "measure": "Residents: share very or extremely concerned. Providers: share listing it among "
                    "their top five concerns. The two questions were asked differently, so compare the "
                    "ranking, not the exact percentages.",
         "views": {"resident": {"title": "Concerns about AV service (residents)",
                                "measure": "Share very or extremely concerned."},
                   "service_provider": {"title": "Concerns about AV service (service providers)",
                                        "measure": "Share listing it among their top five concerns."}}},
        {"id": "compare-service-model", "section": "expectations", "kind": "compare",
         "title": "Most useful (residents) vs. most feasible (providers) service model",
         "resident": {"kind": "single", "column": "Q14"},
         "service_provider": {"kind": "single", "column": "Q8"},
         "pairs": [["On-demand door-to-door", "Door-to-door, on demand", "AV demand-response service"],
                   ["Shuttle / fixed route", "Shuttle connecting common destinations", "AV shuttle on fixed route"],
                   ["Linked to existing transit", "First/last-mile connection to existing transit",
                    "AV integrated into existing volunteer/transit dispatch"],
                   ["Not sure", "Not sure", "Not sure"]],
         "measure": "Share of each group choosing that model.",
         "views": {"resident": {"title": "Most useful service model (residents)",
                                "measure": "Share choosing that model."},
                   "service_provider": {"title": "Most feasible service model (service providers)",
                                        "measure": "Share choosing that model."}}},
    ],
}


# ----------------------------------------------------------------------------
# Preparing the data
# ----------------------------------------------------------------------------
def load_codebook(path):
    """{"resident": {column: question text}, "service_provider": {...}}. Empty if the file is missing."""
    if not path.exists():
        print(f"  codebook not found ({path}); grid items will use their column names")
        return {"resident": {}, "service_provider": {}}
    with open(path, encoding="utf-8") as f:
        book = json.loads(f.read().rstrip("\x00 \r\n\t"))   # file sync can leave NUL bytes at the end
    # The codebook was saved with a broken en dash; put it back so labels read "5–15 miles"
    return {g: {c: str(t).replace("�", "–") for c, t in cols.items()} for g, cols in book.items()}


def answered(series):
    """The non-empty answers of one column, as stripped strings."""
    s = series.dropna().astype(str).str.strip()
    return s[s != ""]


# ----------------------------------------------------------------------------
# Counting. Each function returns {"n": ..., "rows": [{"label", "count", "n"}]} with ALL categories;
# the small-group rule is applied afterwards by suppress().
# ----------------------------------------------------------------------------
def count_single(series, order=None):
    s = answered(series)
    vc = s.value_counts()
    labels = [o for o in (order or []) if o in vc.index] + [v for v in vc.index if v not in (order or [])]
    return {"n": len(s), "ordered": bool(order),
            "rows": [{"label": v, "count": int(vc[v]), "n": len(s)} for v in labels]}


def count_multi(series, exclude=()):
    """Qualtrics stores "select all" answers as one comma-joined string, e.g. "Cash,App payment"."""
    s = answered(series)
    options = s.str.split(",").explode().str.strip()
    vc = options[options != ""].value_counts()
    rows = [{"label": v, "count": int(c), "n": len(s)} for v, c in vc.items() if v not in exclude]
    excluded = {v: int(vc[v]) for v in exclude if v in vc.index}
    return {"n": len(s), "ordered": False, "rows": rows, "excluded": excluded}


def grid_columns(df, prefix):
    """Q10_1, Q10_2 ... in numeric order (Q10_10 after Q10_9); _TEXT columns are left out."""
    pat = re.compile(re.escape(prefix) + r"(\d+)$")
    found = [(int(m.group(1)), c) for c in df.columns if (m := pat.match(c))]
    return [c for _, c in sorted(found)]


def item_label(column, codebook):
    """Matrix rows are named "<question> - <item>" in the codebook; the item is the part after the last " - "."""
    text = codebook.get(column, column)
    return text.rsplit(" - ", 1)[-1].strip()


def count_grid(df, prefix, top, codebook):
    rows = []
    for col in grid_columns(df, prefix):
        s = answered(df[col])
        rows.append({"label": item_label(col, codebook), "count": int(s.isin(top).sum()), "n": len(s)})
    ns = [r["n"] for r in rows]
    return {"n": max(ns) if ns else 0, "n_min": min(ns) if ns else 0, "ordered": False, "rows": rows}


def count_states(df, lat, lon, polys, max_km):
    names, _ = assign_states(df, lat, lon, polys, max_km)
    names = names[names != "Puerto Rico"]
    vc = names.value_counts()
    return {"n": int(vc.sum()), "ordered": False,
            "rows": [{"label": s, "count": int(c), "n": int(vc.sum())} for s, c in vc.items()]}


def round_down_label(n, step=5):
    """43 -> "40+", 38 -> "35+". Below one step the exact number is shown (a "0+" would say nothing)."""
    return f"{n // step * step}+" if n >= step else str(n)


def summary_counts(frames, columns, cfg):
    """
    The "Until now" numbers at the top of the page: exact resident and provider counts, and the number
    of distinct US states with at least one response (exact, or rounded down as set in "states_round_to").
    Uses the same filtered frames as every figure. Only counts leave this function.
    DC and Puerto Rico are not states, so they are not counted.
    """
    geo_path = resolve(MAP_SETTINGS["paths"]["geojson"])
    ensure_geojson(geo_path, MAP_SETTINGS["geojson_urls"])
    polys = load_polygons(geo_path)
    max_km = cfg["filter"].get("max_offshore_km", 60)
    states = set()
    for df in frames.values():
        names, _ = assign_states(df, columns["lat"], columns["lon"], polys, max_km)
        states |= set(names) - {"Puerto Rico", "District of Columbia"}
    return {"residents": len(frames["resident"]), "providers": len(frames["service_provider"]),
            "states": len(states),
            "states_label": (round_down_label(len(states), cfg["states_round_to"]) if cfg.get("states_round_to")
                             else str(len(states)))}


def completion_minutes(df, start="StartDate", end="EndDate"):
    """
    Minutes from StartDate to EndDate for each response, summarized as {"n", "min", "p25", "median", ...}.
    Someone who leaves the survey open and comes back later gets a very long time, so the median
    is the number to quote; the mean and max are pulled up by those few cases.
    """
    if start not in df.columns or end not in df.columns:
        return None
    minutes = (pd.to_datetime(df[end], errors="coerce") - pd.to_datetime(df[start], errors="coerce"))
    minutes = minutes.dt.total_seconds().div(60).dropna()
    minutes = minutes[minutes >= 0]
    if minutes.empty:
        return None
    q = minutes.quantile([0.10, 0.25, 0.5, 0.75, 0.90])
    stats = {"n": int(len(minutes)), "min": minutes.min(), "p10": q[0.10], "p25": q[0.25], "median": q[0.5],
             "p75": q[0.75], "p90": q[0.90], "max": minutes.max(), "mean": minutes.mean()}
    return {k: (v if k == "n" else round(float(v), 1)) for k, v in stats.items()}


def print_completion_times(times):
    print("  Minutes to complete (StartDate to EndDate):")
    print(f"    {'group':<18}{'n':>6}{'min':>8}{'10%':>8}{'25%':>8}{'median':>8}{'75%':>8}{'90%':>8}{'max':>10}{'mean':>8}")
    for group, t in times.items():
        if t:
            print(f"    {group:<18}{t['n']:>6}{t['min']:>8}{t['p10']:>8}{t['p25']:>8}{t['median']:>8}"
                  f"{t['p75']:>8}{t['p90']:>8}{t['max']:>10}{t['mean']:>8}")


def compute(spec, df, codebook):
    kind = spec["kind"]
    if kind == "single":
        return count_single(df[spec["column"]], spec.get("order"))
    if kind == "multi":
        return count_multi(df[spec["column"]], spec.get("exclude", ()))
    if kind == "grid":
        return count_grid(df, spec["prefix"], spec["top"], codebook)
    raise ValueError(f"Unknown chart kind: {kind}")


# ----------------------------------------------------------------------------
# Small-group rule
# ----------------------------------------------------------------------------
def suppress(result, kind, min_cell, other_label="Other"):
    """
    Applies the small-group rule. Returns a copy whose rows are safe to publish, plus "hidden".
    single: small answers are merged into "Other". If "Other" is still small, the next smallest answer
            joins it, so nobody can work out a small count by subtracting the others from n.
    multi/grid: options can overlap, so subtraction reveals nothing; small rows are simply hidden.
    """
    out = copy.deepcopy(result)
    rows = out["rows"]
    if kind != "single":
        out["rows"] = [r for r in rows if r["count"] >= min_cell]
        out["hidden"] = len(rows) - len(out["rows"])
        return out

    small = [r for r in rows if r["count"] < min_cell or r["label"] == other_label]
    if not any(r["count"] < min_cell for r in small):
        out["hidden"] = 0
        return out
    shown = [r for r in rows if r not in small]
    other = sum(r["count"] for r in small)
    merged = len([r for r in small if r["label"] != other_label])
    while other < min_cell and shown:
        smallest = min(shown, key=lambda r: r["count"])
        shown.remove(smallest)
        other += smallest["count"]
        merged += 1
    if other >= min_cell:
        shown.append({"label": other_label, "count": other, "n": out["n"], "other": True})
    out["rows"] = shown
    out["hidden"] = merged
    return out


def pct(count, n):
    return 100.0 * count / n if n else 0.0


def pct_text(value):
    return "<1%" if 0 < value < 1 else f"{value:.0f}%"


def compare_rows(res, sp, pairs, min_cell):
    """One row per pair; a side with fewer than min_cell responses shows "<5" instead of a number."""
    def lookup(result, label):
        for r in result["rows"]:
            if r["label"] == label:
                return r
        return {"count": 0, "n": result["n"]}
    rows = []
    for shown, res_label, sp_label in pairs:
        row = {"label": shown}
        for key, result, label in (("resident", res, res_label), ("service_provider", sp, sp_label)):
            r = lookup(result, label)
            ok = r["count"] >= min_cell
            row[key] = {"pct": pct(r["count"], r["n"]) if ok else None, "count": r["count"] if ok else None,
                        "n": r["n"]}
        rows.append(row)
    return rows


# ----------------------------------------------------------------------------
# Drawing. Titles and captions are shown by the web page, so the images hold only the bars.
# ----------------------------------------------------------------------------
def wrap(text, width):
    return "\n".join(textwrap.wrap(str(text), width)) or str(text)


def _new_figure(n_rows, fig, colors, extra_in=0.0):
    height = 0.35 + extra_in + n_rows * fig["row_in"] * 1.0
    f, ax = plt.subplots(figsize=(fig["width_in"], height), dpi=100, facecolor=colors["surface"])
    ax.set_facecolor(colors["surface"])
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(left=False, bottom=False, labelbottom=False)
    return f, ax


def draw_bars(rows, values, labels_right, path, colors, fig, color):
    """Horizontal bars, one per row, with the value printed at the tip."""
    f, ax = _new_figure(len(rows), fig, colors)
    y = np.arange(len(rows))
    bar_colors = [colors["other"] if r.get("other") else color for r in rows]
    ax.barh(y, values, height=0.62, color=bar_colors)
    ax.set_yticks(y)
    ax.set_yticklabels([wrap(r["label"], fig["wrap"]) for r in rows], fontsize=fig["font_pt"], color=colors["ink"])
    ax.invert_yaxis()
    top = max(values) if len(values) else 1
    ax.set_xlim(0, top * 1.22 or 1)
    for yi, v, text in zip(y, values, labels_right):
        ax.text(v + top * 0.015, yi, text, va="center", ha="left", fontsize=fig["font_pt"],
                weight="bold", color=colors["ink"])
    _save(f, path, fig, colors)


def draw_grouped(rows, series, value_key, fmt, path, colors, fig, legend):
    """Two bars per row (residents, providers) on one shared scale, with a legend above."""
    f, ax = _new_figure(len(rows), fig, colors, extra_in=0.35)
    y = np.arange(len(rows))
    h = 0.36
    top = max([r[s][value_key] or 0 for r in rows for s in series] + [1])
    for i, s in enumerate(series):
        offset = (i - 0.5) * (h + 0.04)
        vals = [r[s][value_key] for r in rows]
        ax.barh(y + offset, [v or 0 for v in vals], height=h, color=colors[s], label=legend[s])
        for yi, v in zip(y, vals):
            text = fmt(v) if v is not None else "<5"
            ax.text((v or 0) + top * 0.015, yi + offset, text, va="center", ha="left",
                    fontsize=fig["font_pt"] - 1, color=colors["ink"] if v is not None else colors["ink_secondary"])
    ax.set_yticks(y)
    ax.set_yticklabels([wrap(r["label"], fig["wrap"]) for r in rows], fontsize=fig["font_pt"], color=colors["ink"])
    ax.invert_yaxis()
    ax.set_xlim(0, top * 1.22)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, frameon=False, fontsize=fig["font_pt"] - 1,
              handlelength=1.0, borderaxespad=0.2)
    _save(f, path, fig, colors)


def _save(f, path, fig, colors):
    path.parent.mkdir(parents=True, exist_ok=True)
    f.savefig(path, dpi=fig["dpi"], facecolor=colors["surface"], bbox_inches="tight", pad_inches=0.12)
    plt.close(f)


# ----------------------------------------------------------------------------
# One figure per chart entry: compute -> suppress -> draw -> describe for the page
# ----------------------------------------------------------------------------
FILTER_NOTE = "Finished responses only. Not a random sample, so results do not represent all rural residents or providers."


def n_text(result):
    if result.get("n_min") is not None and result["n_min"] != result["n"]:
        return f"n = {result['n_min']:,}–{result['n']:,}"
    return f"n = {result['n']:,}"


def make_simple(spec, frames, codebook, cfg, out_dir):
    group = spec["survey"]
    result = compute(spec, frames[group], codebook.get(group, {}))
    if result["n"] < cfg["min_n"]:
        print(f"  skipped {spec['id']}: only {result['n']} answers")
        return None
    safe = suppress(result, spec["kind"], cfg["min_cell"])
    if not safe["rows"]:
        print(f"  skipped {spec['id']}: every answer is below the small-group threshold")
        return None
    if spec["kind"] in ("multi", "grid") and not result.get("ordered"):
        safe["rows"].sort(key=lambda r: -pct(r["count"], r["n"]))

    values = [pct(r["count"], r["n"]) for r in safe["rows"]]
    image = out_dir / f"{spec['id']}.png"
    draw_bars(safe["rows"], values, [pct_text(v) for v in values], image, cfg["colors"], cfg["figure"],
              cfg["colors"][group])

    who = cfg["groups"][group]
    parts = [f"Share of {who} who answered ({n_text(result)})."]
    if spec["kind"] == "multi":
        parts.append("More than one answer was allowed, so shares add up to more than 100%.")
    if spec["kind"] == "grid":
        parts.append("Each item was rated separately; n varies slightly by item.")
    for label, count in result.get("excluded", {}).items():
        if label != "Other" and count >= cfg["min_cell"]:
            parts.append(f"{pct_text(pct(count, result['n']))} chose \"{label}\" (not shown).")
    # The filter, the "not a random sample" note and the small-group rule are stated once in the page's
    # "About these numbers" box (caveats in content/survey_results.json), so captions hold only what is
    # specific to this chart.

    top = max(safe["rows"], key=lambda r: pct(r["count"], r["n"]))
    return {
        "id": spec["id"], "section": spec["section"], "title": spec["title"],
        "groups": [group],          # which survey(s) the figure shows; the page's group buttons filter on it
        "image": cfg["paths"]["image_prefix"] + image.name,
        "alt": f"Bar chart of {spec['title'].lower()}. Highest: {top['label']} "
               f"({pct_text(pct(top['count'], top['n']))}).",
        "caption": " ".join(parts),
        "table": {"columns": ["Answer", "Share", "Count"],
                  "rows": [[r["label"], pct_text(pct(r["count"], r["n"])), r["count"]] for r in safe["rows"]]},
    }


def make_compare(spec, frames, codebook, cfg, out_dir):
    results = {g: compute(spec[g], frames[g], codebook.get(g, {})) for g in ("resident", "service_provider")}
    if min(r["n"] for r in results.values()) < cfg["min_n"]:
        print(f"  skipped {spec['id']}: too few answers in one group")
        return None
    rows = compare_rows(results["resident"], results["service_provider"], spec["pairs"], cfg["min_cell"])
    image = out_dir / f"{spec['id']}.png"
    legend = {g: f"{cfg['groups'][g].capitalize()} ({n_text(results[g])})" for g in results}
    draw_grouped(rows, ["resident", "service_provider"], "pct", pct_text, image, cfg["colors"], cfg["figure"], legend)
    combined = {
        "id": spec["id"], "section": spec["section"], "title": spec["title"],
        "groups": ["resident", "service_provider"],
        "views": ["both"],                           # shown under the page's "All" button
        "image": cfg["paths"]["image_prefix"] + image.name,
        "alt": f"Paired bar chart comparing residents and service providers: {spec['title'].lower()}.",
        "caption": spec.get("measure", ""),          # the general notes are in the page's caveats box
        "table": {"columns": ["Topic", "Residents", "Service providers"],
                  "rows": [[r["label"]] + [pct_text(r[g]["pct"]) if r[g]["pct"] is not None else "<5"
                                           for g in ("resident", "service_provider")] for r in rows]},
    }
    # The same topics for one group at a time (shown under that group's button). A topic with fewer than
    # min_cell answers keeps its row, marked "<5", so the three versions list the same topics.
    singles = []
    for g, suffix in (("resident", "resident"), ("service_provider", "provider")):
        view = spec.get("views", {}).get(g)
        if not view:
            continue
        single_image = out_dir / f"{spec['id']}-{suffix}.png"
        values = [r[g]["pct"] or 0 for r in rows]
        draw_bars(rows, values, [pct_text(r[g]["pct"]) if r[g]["pct"] is not None else "<5" for r in rows],
                  single_image, cfg["colors"], cfg["figure"], cfg["colors"][g])
        singles.append({
            "id": f"{spec['id']}-{suffix}", "section": spec["section"], "title": view["title"],
            "groups": [g],
            "views": [g],
            "image": cfg["paths"]["image_prefix"] + single_image.name,
            "alt": f"Bar chart of {view['title'].lower()}.",
            "caption": f"{view['measure']} Share of {cfg['groups'][g]} who answered ({n_text(results[g])}).",
            "table": {"columns": ["Topic", "Share", "Count"],
                      "rows": [[r["label"], pct_text(r[g]["pct"]) if r[g]["pct"] is not None else "<5",
                                r[g]["count"] if r[g]["count"] is not None else "<5"] for r in rows]},
        })
    return [combined] + singles


def draw_state_map(results, cfg, path):
    """
    One US map with a circle per state for each group (residents black, service providers gold).
    Circle area is proportional to the number of responses, on one scale for both groups.
    Where a state has a marker for both groups, the two sit side by side so neither hides the other.
    States with fewer than min_cell responses get a small hollow ring ("<5"), not a sized circle.
    """
    from matplotlib.transforms import offset_copy
    C, F = cfg["colors"], cfg["figure"]
    M = F["map"]
    geo_path = resolve(MAP_SETTINGS["paths"]["geojson"])
    shapes, states, dest_xy = build_map(load_polygons(geo_path), MAP_SETTINGS["destination"])

    top = max([row["count"] for r in results.values() for row in r["rows"]] + [1])
    max_area = M["max_pt"] ** 2                     # scatter size is an area in points^2
    ring_area = M["small_pt"] ** 2                 # "<5": a small dot filled with the group color

    def area(v):
        return max_area * v / top

    groups = list(results)
    counts = {g: {r["label"]: r["count"] for r in results[g]["rows"] if r["label"] in states.index}
              for g in groups}

    def size(g, state):
        c = counts[g].get(state, 0)
        if c >= cfg["min_cell"]:
            return max(area(c), ring_area) if c > 0 else 0   # exact small counts keep a visible minimum size
        return ring_area

    f, ax = plt.subplots(figsize=(F["width_in"], M["panel_in"] + 1.3), dpi=100, facecolor=C["surface"])
    ax.set_facecolor(C["surface"])
    ax.set_axis_off()
    shapes.plot(ax=ax, color=C["state_fill"], edgecolor=C["state_edge"], linewidth=0.5)
    partners = shapes[shapes.name.isin(M["highlight"])]
    partners.plot(ax=ax, color=C["highlight_fill"], edgecolor=C["highlight_edge"], linewidth=1.1, zorder=2)

    # Draw big circles first so smaller ones stay on top; residents left / providers right when paired
    marks = [(g, s, c) for g in groups for s, c in counts[g].items() if c > 0]
    marks.sort(key=lambda m: -size(m[0], m[1]))
    label_min = max(cfg["min_cell"], 10)            # a number is printed only in a circle big enough to hold it
    labels = {g: sorted([s for s, c in counts[g].items() if c >= label_min],
                        key=lambda s: -counts[g][s])[:3] for g in groups}
    for g, s, c in marks:
        other = [o for o in groups if o != g and counts[o].get(s, 0) > 0]
        dx = 0.0
        if other:                                   # shift apart by roughly the partner's radius
            side = -1 if groups.index(g) == 0 else 1
            dx = side * (np.sqrt(size(other[0], s)) / 2 + 1) * 0.9
        tr = offset_copy(ax.transData, fig=f, x=dx, y=0, units="points")
        p = states.loc[s, "pt"]
        if c >= cfg["min_cell"]:
            ax.scatter([p.x], [p.y], s=size(g, s), color=C[g], alpha=0.7, edgecolor=C["surface"],
                       linewidth=0.8, zorder=3, transform=tr)
            if s in labels[g]:
                ax.text(p.x, p.y, f"{c:,}", ha="center", va="center", fontsize=F["font_pt"] - 3, weight="bold",
                        color=C["surface"] if g == "resident" else C["ink"], zorder=4, transform=tr)
        else:
            ax.scatter([p.x], [p.y], s=ring_area, facecolor=C[g], edgecolor=C["surface"], linewidth=0.5,
                       zorder=5, transform=tr)
    # State abbreviations: just above the state's circle(s); small Northeast states get a callout line
    halo = [withStroke(linewidth=2.2, foreground=C["surface"])]
    for s in states.index:
        code = STATE_CODES.get(s)
        if not code:
            continue
        p = states.loc[s, "pt"]
        strong = s in M["highlight"]
        style = dict(fontsize=F["font_pt"] - 6, color=C["ink"] if strong else C["ink_secondary"],
                     weight="bold" if strong else "normal", path_effects=halo, zorder=6)
        if code in M["callouts"]:
            ax.annotate(code, (p.x, p.y), xytext=M["callouts"][code], textcoords="offset points",
                        ha="center", va="center", annotation_clip=False,
                        arrowprops=dict(arrowstyle="-", color=C["ink_secondary"], linewidth=0.5,
                                        shrinkA=0, shrinkB=2), **style)
        else:
            r = max([np.sqrt(size(g, s)) / 2 for g in groups if counts[g].get(s, 0) > 0] + [0])
            place = M["label_place"].get(code, "above")
            xy, ha, va = {"above": ((0, r + 4), "center", "bottom" if r else "center"),
                          "below": ((0, -r - 4), "center", "top"),
                          "right": ((r + 3, 0), "left", "center"),
                          "left": ((-r - 3, 0), "right", "center")}[place]
            ax.annotate(code, (p.x, p.y), xytext=xy, textcoords="offset points", ha=ha, va=va, **style)

    # Destination: Milwaukee (where the surveys come from), a small diamond above the circles
    ax.scatter([dest_xy[0]], [dest_xy[1]], s=M["destination_pt"] ** 2, marker="D", facecolor=C["surface"],
               edgecolor=C["ink"], linewidth=1.1, zorder=7)

    minx, miny, maxx, maxy = shapes.total_bounds
    ax.set_xlim(minx, maxx)
    ax.set_ylim(miny, maxy)
    ax.set_aspect("equal")

    # Legend above the map: the two groups and the partner-state shading
    handles = [ax.scatter([], [], s=90, color=C[g], alpha=0.7) for g in groups]
    handles.append(matplotlib.patches.Patch(facecolor=C["highlight_fill"], edgecolor=C["highlight_edge"],
                                            linewidth=1.1))
    handles.append(ax.scatter([], [], s=M["destination_pt"] ** 2, marker="D", facecolor=C["surface"],
                              edgecolor=C["ink"], linewidth=1.1))
    ax.legend(handles, [f"{cfg['groups'][g].capitalize()} ({n_text(results[g])})" for g in groups]
              + [M["highlight_label"], MAP_SETTINGS["destination"]["label"]],
              loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, frameon=False,
              fontsize=F["font_pt"] - 2, handletextpad=0.3, columnspacing=1.4, borderaxespad=0.2)

    # Size key: reference circles on the shared scale, plus the "<5" ring
    f.tight_layout(rect=(0, 0.17, 1, 1))
    key = f.add_axes([0.1, 0.0, 0.8, 0.15])
    key.set_axis_off()
    key.set_xlim(0, 1)
    key.set_ylim(0, 1)
    key.text(0.5, 0.95, "Responses per state (circle area)", ha="center", va="top",
             fontsize=F["font_pt"] - 2, color=C["ink"])
    items = ([(area(v), f"{v:,}", "none") for v in M["legend_values"]]
             + ([(ring_area, f"fewer than {cfg['min_cell']}", C["ink_secondary"])] if cfg["min_cell"] > 1 else []))
    for i, (sz, text, face) in enumerate(items):
        x = 0.08 + i * 0.25
        key.scatter([x], [0.35], s=sz, facecolor=face, edgecolor=C["ink_secondary"], linewidth=0.9,
                    clip_on=False)
        key.annotate(text, (x, 0.35), xytext=(np.sqrt(sz) / 2 + 5, 0), textcoords="offset points",
                     ha="left", va="center", fontsize=F["font_pt"] - 3, color=C["ink_secondary"])
    _save(f, path, F, C)


def state_map_counts(results, groups, min_cell):
    """
    Per-state counts for the interactive map: [{"name", "code", <group>: n or None, "total": n or None}].
    Only aggregated counts leave this function, never rows or coordinates.
    A count from 1 to min_cell - 1 becomes None (shown as "<5"); 0 stays 0.
    The total is also None when it would give a hidden count back: with one group hidden, total minus
    the shown group is the hidden count. With two or more hidden, their sum must itself reach min_cell.
    """
    counts = {g: {r["label"]: r["count"] for r in results[g]["rows"]} for g in groups}
    out = []
    for name in sorted(STATE_CODES):
        raw = {g: counts[g].get(name, 0) for g in groups}
        hidden = [g for g in groups if 0 < raw[g] < min_cell]
        row = {"name": name, "code": STATE_CODES[name]}
        row.update({g: None if g in hidden else raw[g] for g in groups})
        hidden_sum = sum(raw[g] for g in hidden)
        safe = not hidden or (len(hidden) >= 2 and hidden_sum >= min_cell)
        row["total"] = sum(raw.values()) if safe else None
        out.append(row)
    return out


def export_map_shapes(path, width=960):
    """
    State outlines for the browser map, projected exactly like the PNG (Albers, with Alaska and Hawaii
    as insets) and written as SVG path strings, so the page needs no map library.
    Only geography goes in this file: outlines, a label point per state, and Milwaukee.
    """
    shapes, states, dest_xy = build_map(load_polygons(resolve(MAP_SETTINGS["paths"]["geojson"])),
                                        MAP_SETTINGS["destination"])
    minx, miny, maxx, maxy = shapes.total_bounds
    k = width / (maxx - minx)                       # metres -> SVG units; SVG y grows downward

    def xy(x, y):
        return round((x - minx) * k, 1), round((maxy - y) * k, 1)

    def ring(coords):
        return "M" + "L".join("%g,%g" % xy(x, y) for x, y in list(coords)[:-1]) + "Z"

    def path_d(geom):
        polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
        return "".join(ring(p.exterior.coords) + "".join(ring(i.coords) for i in p.interiors) for p in polys)

    rows = []
    for name, geom in sorted(zip(shapes.name, shapes.geometry)):
        x, y = xy(states.loc[name, "pt"].x, states.loc[name, "pt"].y)
        rows.append({"name": name, "code": STATE_CODES.get(name, ""), "x": x, "y": y,
                     "d": path_d(geom.simplify(0.6 / k, preserve_topology=True))})
    dx, dy = xy(dest_xy[0], dest_xy[1])
    data = {"width": width, "height": round((maxy - miny) * k, 1), "states": rows,
            "destination": {"x": dx, "y": dy}}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
        f.write("\n")


def state_map_payload(results, cfg):
    """Everything the browser map needs besides the outlines: counts, colors, partner states, sizes."""
    groups = list(results)
    C, F = cfg["colors"], cfg["figure"]
    M = F["map"]
    states = state_map_counts(results, groups, cfg["min_cell"])
    shown = [s[g] for s in states for g in groups if s[g]]
    return {
        "shapes": cfg["paths"]["map_shapes_url"],
        "min_cell": cfg["min_cell"],
        # "unit" is the word after a number ("96 residents", "<5 providers"); "short" labels the toggle
        "groups": [{"id": g, "label": cfg["groups"][g].capitalize(), "unit": cfg["groups"][g].split()[-1],
                    "short": cfg["groups"][g].split()[-1].capitalize(), "n": results[g]["n"], "color": C[g]}
                   for g in groups],
        "states": states,
        "partners": M["highlight"],
        "partner_label": M["highlight_label"],
        "colors": {k: C[k] for k in ("surface", "ink", "ink_secondary", "state_fill", "state_edge",
                                     "highlight_fill", "highlight_edge")},
        # Sizes in points of the PNG, so the browser can scale them the same way
        "sizes": {"figure_width_pt": F["width_in"] * 72, "max_pt": M["max_pt"], "small_pt": M["small_pt"],
                  "top": max(shown + [1]),
                  "legend_values": M["legend_values"]},
        "labels": {"callouts": M["callouts"], "place": M["label_place"]},
    }


def make_states(spec, frames, columns, cfg, out_dir):
    geo_path = resolve(MAP_SETTINGS["paths"]["geojson"])
    ensure_geojson(geo_path, MAP_SETTINGS["geojson_urls"])
    polys = load_polygons(geo_path)
    max_km = cfg["filter"].get("max_offshore_km", 60)
    results = {g: count_states(frames[g], columns["lat"], columns["lon"], polys, max_km) for g in frames}

    # Table: top states by total; the rest (and any state too small to show) go into one row
    totals = {}
    for g, r in results.items():
        for row in r["rows"]:
            totals[row["label"]] = totals.get(row["label"], 0) + row["count"]
    ranked = sorted(totals, key=lambda s: (-totals[s], s))[:cfg["figure"]["top_states"]]
    rows = []
    for state in ranked + ["All other states"]:
        row = {"label": state}
        for g, r in results.items():
            counts = {x["label"]: x["count"] for x in r["rows"]}
            c = (sum(v for k, v in counts.items() if k not in ranked) if state == "All other states"
                 else counts.get(state, 0))
            row[g] = {"count": c if c == 0 or c >= cfg["min_cell"] else None}   # 0 is shown as 0, not "<5"
        rows.append(row)
    image = out_dir / f"{spec['id']}.png"
    draw_state_map(results, cfg, image)                 # static PNG: fallback when the browser map fails
    export_map_shapes(resolve(cfg["paths"]["map_shapes"]))
    return {
        "map": state_map_payload(results, cfg),
        "id": spec["id"], "section": spec["section"], "title": spec["title"],
        "groups": list(results),
        "image": cfg["paths"]["image_prefix"] + image.name,
        "alt": f"Map of the United States with circles on each state, sized by the number of responses, "
               f"black for residents and gold for service providers; "
               f"most responses are from {ranked[0] if ranked else 'no state'}.",
        # No caption: the map's key explains the circles, and the location and "<5" notes are in the caveats box
        "caption": "",
        "table": {"columns": ["State", "Residents", "Service providers"],
                  "rows": [[r["label"]] + [f"{r[g]['count']:,}" if r[g]["count"] is not None else "<5"
                                           for g in results] for r in rows]},
    }


def write_page_json(path, generated):
    """Replaces only the "generated" part of survey_results.json, so the hand-written page text is kept."""
    page = {}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            page = json.load(f)
    page["generated"] = generated
    with open(path, "w", encoding="utf-8") as f:
        json.dump(page, f, indent=2, ensure_ascii=False)
        f.write("\n")


# ----------------------------------------------------------------------------
# Main entry point
# ----------------------------------------------------------------------------
def analyze_survey(resident_response, service_provider_response, columns, settings=None):
    """
    resident_response, service_provider_response : pandas DataFrames (see py/load_responses.py)
    columns : dict with the latitude/longitude column names, {"lat": ..., "lon": ...}
    settings: optional dict that overrides entries of SETTINGS (nested dicts are merged)
    """
    cfg = merge(SETTINGS, settings)
    paths = cfg["paths"]
    out_dir = resolve(paths["charts_dir"])
    codebook = load_codebook(resolve(paths["codebook"]))

    print("Survey analysis:")
    # Answer text is needed for every chart: stop here (writing nothing) if the export has number codes
    check_choice_text(resident_response, "resident", CHOICE_TEXT_CHECK["resident"])
    check_choice_text(service_provider_response, "service provider", CHOICE_TEXT_CHECK["service provider"])
    # Same cleaning as the main page (py/clean.py); "cleaning" holds only counts, saved for the record
    cleaned, cleaning = clean_responses(resident_response, service_provider_response, cfg["filter"], cfg["eligibility"],
                                        write_review=True)
    resident, provider = cleaned["resident"], cleaned["service_provider"]
    frames = {"resident": resident, "service_provider": provider}

    times = {}
    for g, df in frames.items():
        col = cfg["completion_time"]["answered"].get(g)
        times[cfg["groups"][g]] = completion_minutes(df[df[col].notna()] if col in df.columns else df)
    print_completion_times(times)

    figures = []
    for spec in cfg["charts"]:
        if spec["kind"] == "compare":
            fig = make_compare(spec, frames, codebook, cfg, out_dir)
        elif spec["kind"] == "states":
            fig = make_states(spec, frames, columns, cfg, out_dir)
        else:
            fig = make_simple(spec, frames, codebook, cfg, out_dir)
        # A comparison gives three figures (combined, residents only, providers only); the others give one
        for one in (fig if isinstance(fig, list) else [fig] if fig else []):
            if spec.get("wide"):
                one["wide"] = True
            # Which of the page's buttons show it: a one-group chart under its group and "All";
            # the map under every button. Comparison charts set their own.
            one.setdefault("views", one["groups"] + ["both"] if len(one["groups"]) == 1
                           else ["resident", "service_provider", "both"])
            figures.append(one)
            print(f"  wrote {one['image']}")

    generated = {
        "updated": date.today().isoformat(),
        "version": datetime.now().strftime("%Y%m%d%H%M%S"),   # added to image addresses so browsers reload them
        "filter": FILTER_NOTE,
        # "Until now" band in the Overview section and the counts in the Method note
        "summary": summary_counts(frames, columns, cfg),
        "cleaning": cleaning,            # not shown on the page; how many rows each cleaning rule removed
        "completion_minutes": times,     # not shown on the page; for reports and the survey description
        "figures": figures,
    }
    write_page_json(resolve(paths["json"]), generated)
    print(f"Wrote {resolve(paths['json'])} ({len(figures)} figures)")
    if paths.get("appendix"):
        write_appendix(resolve(paths["appendix"]), generated, cfg["eligibility"])
        print(f"Wrote {resolve(paths['appendix'])}")
    return generated
