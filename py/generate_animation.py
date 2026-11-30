"""
generate_animation.py  -  survey-response animation from the real Qualtrics data.

Particles travel along arcs from every US state (50 + DC) into Milwaukee, Wisconsin.
Each response is placed in a state from its LocationLatitude / LocationLongitude columns.
Outputs: an animated GIF, a final-frame PNG, and a bar chart of responses by state.

Called from main.py:
    generate_animation(resident_response, service_provider_response, config)

Everything you normally change is in SETTINGS just below. Paths are relative to the project root.
"""
import copy
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import shape
from shapely import affinity
import matplotlib
matplotlib.use("Agg")                      # draw to memory, no window needed
import matplotlib.colors
import matplotlib.patches
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patheffects import withStroke
from PIL import Image

# Cleaning is shared with py/analyze_survey.py so both pages count the same people.
# filter_responses and cleaning_steps are re-exported here for older imports.
from py.clean import (ELIGIBILITY, FILTER, MIN_CELL, STATE_FROM_ZIP, ZIP_COLUMN,  # noqa: F401
                      clean_responses, cleaning_steps, filter_responses, load_zip_states, states_from_zip)

ROOT = Path(__file__).resolve().parent.parent

SETTINGS = {
    "title": "",                  # title drawn inside the animation; "" = none (the web page shows its own)
    "counter_label": "responses",
    "other_states_label": "Other states",     # legend: states outside the top N (dark grey)

    "destination": {"label": "Milwaukee, WI", "lat": 43.0389, "lon": -87.9065, "state": "Wisconsin"},

    # Highlighted (partner) states: map/arc/legend color and where the label sits.
    "highlight_states": {
        "Georgia":    {"color": "#eb6834", "label_offset": [0.04, -0.09]},
        "Oklahoma":   {"color": "#1baf7a", "label_offset": [0.0, -0.08]},
        "Maryland":   {"color": "#eda100", "label_offset": [0.07, -0.05]},
        "Washington": {"color": "#e87ba4", "label_offset": [0.0, 0.07]},
    },

    # Which responses to count: the same rules as the survey results page (see py/clean.py)
    "filter": FILTER,
    "eligibility": ELIGIBILITY,
    "min_cell": MIN_CELL,         # a group with fewer responses in a state is shown as "<5", never exactly

    "animation": {
        "fps": 24, "duration_s": 6.0, "emit_end_s": 3.6, "travel_s": 1.35, "hold_s": 1.0,
        "trail_frames": 7, "max_particles_per_state": 14, "min_particles_highlighted": 9,
        "responses_per_particle": "auto", "seed": 7,
    },

    "bar_chart": {"enabled": True, "title": "",   # "" = no title inside the image (the page has one)
                  "top_n": 15,      # the N states with most responses get their own bar (light grey)
                  "width_px": 960, "height_px": 880},

    "image": {"width_px": 960, "height_px": 880, "dpi": 120, "gif_colors": 96},

    "colors": {
        "surface": "#fcfcfb", "state_fill": "#f0efec", "state_edge": "#c3c2b7", "arc_guide": "#e1e0d9",
        "series": "#2a78d6", "series_dark": "#1c5cab", "series_light": "#9ec5f4",
        "destination": "#7b4fc9",     # Wisconsin (host state): its own color in both images
        # Same scheme in the animation and the bar chart: partner states in their colors (highlight_states),
        # the top N states light grey, every other state dark grey
        "top_states": "#a9a7a0", "other_states": "#5f5e5a",
        "ink": "#0b0b0b", "ink_secondary": "#52514e",
    },

    "paths": {
        "geojson": "py/data/us-states.json",
        "output_gif": "content/images/charts/survey_to_wisconsin.gif",
        "output_png": "content/images/charts/survey_to_wisconsin_final.png",
        "output_chart_png": "content/images/charts/responses_by_state.png",
        # The main page's Results section: its "generated" part gets a new version stamp on every run,
        # so browsers load the new images instead of their cached copies
        "results_json": "content/results.json",
    },

    "geojson_urls": [
        "https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json"
    ],
}


def resolve(path_text):
    p = Path(path_text)
    return p if p.is_absolute() else ROOT / p


def merge(base, extra):
    """Copy of base with the keys from extra layered on top (nested dicts are merged)."""
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


# ----------------------------------------------------------------------------
# State outlines
# ----------------------------------------------------------------------------
def ensure_geojson(path, urls):
    """The state-outline file. Downloaded once if it is not already there."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    for url in urls:
        try:
            print(f"Downloading state outlines from {url} ...")
            urllib.request.urlretrieve(url, path)
            return
        except Exception as error:
            print(f"  could not download: {error}")
    sys.exit(f"Could not get the US state map. Save a US-states GeoJSON as {path}")


def load_polygons(geojson_path):
    """All areas in the file (50 states + DC + Puerto Rico) as a GeoDataFrame in lat/lon."""
    with open(geojson_path, encoding="utf-8") as f:
        gj = json.load(f)
    rows = [{"name": ft["properties"]["name"], "geometry": shape(ft["geometry"])} for ft in gj["features"]]
    return gpd.GeoDataFrame(rows, crs="EPSG:4326")


# ----------------------------------------------------------------------------
# Responses -> state counts
# ----------------------------------------------------------------------------
def assign_states(df, lat_col, lon_col, polys, max_km):
    """
    State name for each row. Returns (Series of names, info dict).
    Residents (rows with a reported ZIP column): the state of that ZIP in the USDA RUCA file, as in
    Dr. Li's analysis. Everyone else, or with STATE_FROM_ZIP off: the approximate latitude/longitude
    from the internet connection.
    """
    lookup = load_zip_states() if STATE_FROM_ZIP and ZIP_COLUMN in df.columns else None
    if lookup is not None:
        names = states_from_zip(df, lookup)
        info = {"rows": len(df), "method": "reported ZIP", "not_placed": int(names.isna().sum())}
        return names.dropna(), info
    for col in (lat_col, lon_col):
        if col not in df.columns:
            sys.exit(f"Column '{col}' not found. Check the names in `config` in py/load_responses.py.")
    lat = pd.to_numeric(df[lat_col], errors="coerce")
    lon = pd.to_numeric(df[lon_col], errors="coerce")
    ok = lat.between(-90, 90) & lon.between(-180, 180)
    info = {"rows": len(df), "method": "internet location", "no_location": int((~ok).sum()), "snapped": 0,
            "outside": 0}

    pts = gpd.GeoDataFrame({"row": df.index[ok]}, geometry=gpd.points_from_xy(lon[ok], lat[ok]),
                           crs="EPSG:4326")
    joined = gpd.sjoin(pts, polys[["name", "geometry"]], how="left", predicate="within")
    joined = joined[~joined.index.duplicated(keep="first")]

    missing = joined["name"].isna()
    if missing.any():       # IP locations near a coast or border can fall just outside the outline
        near = gpd.sjoin_nearest(pts.loc[joined.index[missing]].to_crs("EPSG:5070"),
                                 polys[["name", "geometry"]].to_crs("EPSG:5070"),
                                 how="left", max_distance=max_km * 1000)
        near = near[~near.index.duplicated(keep="first")]
        found = near["name"].dropna()
        joined.loc[found.index, "name"] = found
        info["snapped"] = len(found)
        info["outside"] = int(joined["name"].isna().sum())

    names = pd.Series(joined["name"].values, index=joined["row"].values)
    return names.dropna(), info


def count_by_group(frames, lat_col, lon_col, polys, max_km, valid_states):
    """{"resident": {state: n}, "service_provider": {state: n}} from the cleaned frames, plus a printed summary."""
    out = {}
    for group, df in frames.items():
        names, info = assign_states(df, lat_col, lon_col, polys, max_km)
        names = names[names != "Puerto Rico"]
        out[group] = {state: int(n) for state, n in names.value_counts().items()}
        if info["method"] == "reported ZIP":
            print(f"    {group}: placed {len(names)} by reported ZIP; no state for the ZIP {info['not_placed']}")
        else:
            print(f"    {group}: placed {len(names)} by internet location; no coordinates {info['no_location']}; "
                  f"snapped from just offshore {info['snapped']}; outside the US {info['outside']}")
        unknown = [st for st in out[group] if st not in valid_states]
        if unknown:
            sys.exit(f"Unexpected area names: {unknown}")
    return out


def state_palette(totals, cfg):
    """
    One color per state, used by BOTH the animation and the bar chart:
    partner states and Wisconsin in their own colors, the top N states (by responses) light grey,
    every other state dark grey. Returns (color_of, top_states, legend_items).
    """
    C = cfg["colors"]
    dest_state = cfg["destination"]["state"]
    partners = {dest_state: C["destination"], **{n: v["color"] for n, v in cfg["highlight_states"].items()}}
    n_top = cfg["bar_chart"].get("top_n", 15)
    ranked = sorted((n for n, c in totals.items() if c > 0), key=lambda n: (-totals[n], n))
    top = [n for n in ranked if n not in partners][:n_top]

    def color_of(name):
        return partners.get(name) or (C["top_states"] if name in top else C["other_states"])

    legend = (list(partners.items()) + [(f"Top {n_top} states", C["top_states"]),
                                        (cfg.get("other_states_label", "Other states"), C["other_states"])])
    return color_of, top, legend


def summary_line(frames):
    """'1,473 responses (1,426 residents + 47 service providers)': the same people as the survey results page."""
    r, p = len(frames["resident"]), len(frames["service_provider"])
    return f"{r + p:,} responses ({r:,} residents + {p:,} service providers)"


# ----------------------------------------------------------------------------
# Map geometry: lower 48 in Albers, Alaska and Hawaii as small insets
# ----------------------------------------------------------------------------
def build_map(polys, dest):
    gdf = polys[polys.name != "Puerto Rico"].reset_index(drop=True)
    if len(gdf) != 51:
        sys.exit(f"Expected 51 areas (50 states + DC) in the map file, found {len(gdf)}.")

    albers = "ESRI:102003"
    low48 = gdf[~gdf.name.isin(["Alaska", "Hawaii"])].to_crs(albers)
    ak = gdf[gdf.name == "Alaska"].to_crs("EPSG:3338")
    hi = gdf[gdf.name == "Hawaii"].to_crs("ESRI:102007")

    def place(g, scale, xy):
        geom = g.geometry.iloc[0]
        geom = affinity.scale(geom, xfact=scale, yfact=scale, origin="centroid")
        c = geom.centroid
        return affinity.translate(geom, xoff=xy[0] - c.x, yoff=xy[1] - c.y)

    minx, miny, maxx, maxy = low48.total_bounds
    ak_geom = place(ak, 0.20, (minx + 0.10 * (maxx - minx), miny + 0.04 * (maxy - miny)))
    hi_geom = place(hi, 1.3, (minx + 0.30 * (maxx - minx), miny + 0.00 * (maxy - miny)))
    frames_geo = gpd.GeoDataFrame(
        list(low48[["name", "geometry"]].to_dict("records"))
        + [{"name": "Alaska", "geometry": ak_geom}, {"name": "Hawaii", "geometry": hi_geom}],
        crs=albers,
    )
    states = frames_geo.set_index("name")
    states["pt"] = states.geometry.representative_point()    # where each state's arc starts
    pt = gpd.GeoSeries.from_xy([dest["lon"]], [dest["lat"]], crs="EPSG:4326").to_crs(albers).iloc[0]
    return frames_geo, states, np.array([pt.x, pt.y])


def arc_points(p0, p1, k=0.22, n=60):
    """Curved path from p0 to p1 (a quadratic Bezier bowing upward)."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = p1 - p0
    length = np.linalg.norm(d)
    perp = np.array([-d[1], d[0]]) / length
    if perp[1] < 0:
        perp = -perp
    ctrl = (p0 + p1) / 2 + perp * k * length
    t = np.linspace(0, 1, n)[:, None]
    return (1 - t) ** 2 * p0 + 2 * (1 - t) * t * ctrl + t ** 2 * p1


def ease(t):
    return t * t * (3 - 2 * t)      # smooth start and stop


# ----------------------------------------------------------------------------
# Companion figure: horizontal bar chart of responses by state
# ----------------------------------------------------------------------------
def stamp_results_page(path):
    """
    Writes a new version stamp into the "generated" part of content/results.json (the rest of the file,
    edited by hand, is kept). js/main.js adds it to the image addresses (image.gif?v=...), so a browser
    that has the old picture cached downloads the new one.
    """
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        page = json.load(f)
    page["generated"] = {"version": datetime.now().strftime("%Y%m%d%H%M%S"),
                         "updated": datetime.now().date().isoformat()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(page, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"Updated {path} (version {page['generated']['version']})")


def draw_title(fig, title, ink):
    """Optional title at the top of an image. Returns the height for the legend row below it."""
    if not title:
        return 0.955                    # no title: the legend moves up into its place
    fig.text(0.5, 0.955, title, ha="center", va="center", fontsize=17, color=ink, weight="bold")
    return 0.905


def draw_legend(fig, items, y, ink):
    """One centered row of colored squares with labels, at height y (figure fraction)."""
    # Each item is as wide as its label (about 0.0072 of the figure per character at 9 pt, plus a gap), so long
    # labels such as "Top 15 states" do not run into the next square
    widths = [0.02 + 0.0072 * len(lab) + 0.04 for lab, _ in items]
    x = 0.5 - 0.5 * sum(widths)
    for (lab, col), w in zip(items, widths):
        fig.add_artist(matplotlib.patches.FancyBboxPatch(
            (x, y - 0.007), 0.014, 0.014, boxstyle="round,pad=0,rounding_size=0.003",
            transform=fig.transFigure, facecolor=col, edgecolor="none"))
        fig.text(x + 0.02, y, lab, ha="left", va="center", fontsize=9, color=ink)
        x += w


def bar_rows(by_group, cfg):
    """
    Rows of the bar chart: (state, value drawn, label). Uses the same small-group rule as the survey results
    map, so nothing can be worked out by comparing the two pages:
      - no group in the state has 1-4 responses: the total, e.g. "102 (7%)"
      - one group has 1-4: only the other group is drawn and the label says so, e.g. "73 + <5"
    The hidden part goes into the last bar ("All other responses"), so it cannot be found by subtraction.
    """
    min_cell = cfg.get("min_cell", MIN_CELL)
    groups = list(by_group)
    states = set().union(*[set(d) for d in by_group.values()])
    grand = sum(sum(d.values()) for d in by_group.values())
    shown_value, label = {}, {}
    for st in states:
        counts = {g: by_group[g].get(st, 0) for g in groups}
        hidden = [g for g in groups if 0 < counts[g] < min_cell]
        visible = sum(c for g, c in counts.items() if g not in hidden)
        shown_value[st] = visible
        if hidden and visible:
            label[st] = f"{visible:,} + <{min_cell}"
        elif hidden:
            label[st] = f"<{min_cell}"
        else:
            share = visible / grand * 100 if grand else 0
            label[st] = f"{visible:,}  ({'<1%' if share < 1 else f'{share:.0f}%'})"
    return shown_value, label, grand


def make_bar_chart(by_group, frames, cfg, out_png):
    bc = cfg["bar_chart"]
    if not bc.get("enabled", True):
        return False
    C, IMG = cfg["colors"], cfg["image"]
    SURFACE, INK, INK2 = C["surface"], C["ink"], C["ink_secondary"]
    dest_state = cfg["destination"]["state"]
    W_PX, H_PX, DPI = bc.get("width_px", IMG["width_px"]), bc.get("height_px", IMG["height_px"]), IMG["dpi"]

    shown_value, label, grand = bar_rows(by_group, cfg)
    totals = {st: sum(d.get(st, 0) for d in by_group.values()) for st in shown_value}
    color_of, top, legend_items = state_palette(totals, cfg)
    partners = [dest_state, *cfg["highlight_states"]]
    keep = top + [n for n in partners if totals.get(n, 0) > 0]          # partner states are always shown
    rows = sorted(keep, key=lambda n: (-shown_value[n], n))

    labels = list(rows)
    values = [shown_value[n] for n in rows]
    texts = [label[n] for n in rows]
    colors = [color_of(n) for n in rows]
    n_rest = sum(1 for n, c in totals.items() if c > 0 and n not in keep)
    rest = len(frames["resident"]) + len(frames["service_provider"]) - sum(values)   # everything not drawn above
    if rest > 0:
        labels.append(f"All other states ({n_rest})")     # also holds the "<5" parts of the bars above
        values.append(rest)
        share = rest / (len(frames["resident"]) + len(frames["service_provider"])) * 100
        texts.append(f"{rest:,}  ({'<1%' if share < 1 else f'{share:.0f}%'})")
        colors.append(C["other_states"])

    fig = plt.figure(figsize=(W_PX / DPI, H_PX / DPI), dpi=DPI, facecolor=SURFACE)
    ax = fig.add_axes([0.27, 0.10, 0.63, 0.80])
    ax.set_facecolor(SURFACE)
    y = np.arange(len(values))
    ax.barh(y, values, height=0.68, color=colors)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=10.5, color=INK)
    ax.invert_yaxis()
    top_v = max(values)
    ax.set_xlim(0, top_v * 1.32)
    ax.set_xticks([])
    ax.tick_params(left=False, bottom=False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    for yi, v, t in zip(y, values, texts):
        ax.text(v + top_v * 0.015, yi, t, va="center", ha="left", fontsize=10, weight="bold", color=INK)

    legend_y = draw_title(fig, bc.get("title", ""), INK)
    draw_legend(fig, legend_items, legend_y, INK2)
    fig.text(0.5, 0.05, summary_line(frames), ha="center", va="center", fontsize=14, color=INK, weight="bold")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=DPI, facecolor=SURFACE)
    plt.close(fig)
    return True


# ----------------------------------------------------------------------------
# Main entry point
# ----------------------------------------------------------------------------
def generate_animation(resident_response, service_provider_response, columns,
                       settings=None, make_gif=True, make_chart=True):
    """
    resident_response, service_provider_response : pandas DataFrames (see py/load_responses.py)
    columns : dict with the latitude/longitude column names, {"lat": ..., "lon": ...}
    settings: optional dict that overrides entries of SETTINGS (nested dicts are merged)
    make_gif=False skips the slow GIF and only makes the bar chart and counts.
    """
    cfg = merge(SETTINGS, settings)
    paths = cfg["paths"]
    out_gif, out_png = resolve(paths["output_gif"]), resolve(paths["output_png"])
    chart_path = resolve(paths["output_chart_png"])
    geojson_path = resolve(paths["geojson"])

    A, IMG, C = cfg["animation"], cfg["image"], cfg["colors"]
    dest = cfg["destination"]
    HIGHLIGHT = {n: v["color"] for n, v in cfg["highlight_states"].items()}
    SURFACE, STATE_FILL, STATE_EDGE, ARC_GUIDE = C["surface"], C["state_fill"], C["state_edge"], C["arc_guide"]
    BLUE, BLUE_DARK, BLUE_LIGHT = C["series"], C["series_dark"], C["series_light"]
    INK, INK2 = C["ink"], C["ink_secondary"]

    # ---- data: responses -> counts per state ----
    ensure_geojson(geojson_path, cfg["geojson_urls"])
    polys = load_polygons(geojson_path)
    frames_geo, states, dest_xy = build_map(polys, dest)
    dest_state = dest["state"]

    print("Counting responses by state (same cleaning as the survey results page):")
    frames_in, _ = clean_responses(resident_response, service_provider_response, cfg["filter"], cfg["eligibility"])
    by_group = count_by_group(frames_in, columns["lat"], columns["lon"], polys,
                              cfg["filter"].get("max_offshore_km", 60), set(states.index))
    counts = {n: sum(d.get(n, 0) for d in by_group.values()) for n in states.index}
    color_of, top_states, legend_items = state_palette(counts, cfg)
    SUMMARY = summary_line(frames_in)
    TOTAL = sum(counts.values())
    if TOTAL == 0:
        sys.exit("No responses could be placed in a state; nothing to animate.")
    for n in HIGHLIGHT:
        if n not in states.index:
            sys.exit(f"SETTINGS: highlighted state '{n}' is not a valid state name.")
    print(f"Total: {TOTAL:,} responses from {sum(1 for v in counts.values() if v)} states/areas")
    for n, c in sorted(counts.items(), key=lambda x: -x[1])[:10]:
        if c:
            print(f"    {n}: {c}")

    # ---- companion bar chart (fast) ----
    if make_chart and make_bar_chart(by_group, frames_in, cfg, chart_path):
        print(f"Wrote {chart_path}")
    if not make_gif:
        stamp_results_page(resolve(paths["results_json"]))
        return counts

    # ---- arcs and particles ----
    arcs = {n: arc_points((states.loc[n, "pt"].x, states.loc[n, "pt"].y), dest_xy)
            for n in states.index if n != dest_state and counts[n] > 0}

    FPS, DURATION = A["fps"], A["duration_s"]
    NF = int(FPS * DURATION)
    EMIT_END, TRAVEL, TRAIL = A["emit_end_s"], A["travel_s"], A["trail_frames"]
    if EMIT_END + TRAVEL > DURATION:
        sys.exit("SETTINGS: emit_end_s + travel_s must be no more than duration_s.")
    rpp = A["responses_per_particle"]
    if rpp == "auto":
        rpp = max(1.0, TOTAL / 165.0)   # about 165 particles in total, whatever the sample size
    rng = np.random.default_rng(A["seed"])

    particles = []   # (state, start time, responses carried)
    for n, c in counts.items():
        if n == dest_state or c == 0:
            continue
        k = int(np.clip(round(c / rpp), 2, A["max_particles_per_state"]))
        if n in HIGHLIGHT:
            k = max(k, A["min_particles_highlighted"])
        for s in np.sort(rng.uniform(0.15, EMIT_END, k)):
            particles.append((n, s, c / k))
    particles.sort(key=lambda p: p[1])
    if not particles:
        sys.exit("All responses are from the destination state; there is nothing to animate.")
    arrival = np.array([p[1] + TRAVEL for p in particles])
    weights = np.array([p[2] for p in particles])

    def pcolor(n):
        return color_of(n)                      # same color as the state's bar in the bar chart

    def pcolor_dark(n):
        return tuple(np.array(matplotlib.colors.to_rgb(color_of(n))) * 0.8)

    p_col = np.array([matplotlib.colors.to_rgb(pcolor(p[0])) for p in particles])
    p_col_dark = np.array([pcolor_dark(p[0]) for p in particles])

    # ---- figure ----
    W_PX, H_PX, DPI = IMG["width_px"], IMG["height_px"], IMG["dpi"]
    fig = plt.figure(figsize=(W_PX / DPI, H_PX / DPI), dpi=DPI, facecolor=SURFACE)
    ax = fig.add_axes([0.02, 0.10, 0.96, 0.80])
    ax.set_facecolor(SURFACE)
    ax.set_aspect("equal")
    ax.axis("off")
    xmin, ymin, xmax, ymax = frames_geo.total_bounds
    pad = 0.03 * (xmax - xmin)
    ax.set_xlim(xmin - pad, xmax + pad)
    ax.set_ylim(ymin - pad, ymax + pad)

    others = frames_geo[~frames_geo.name.isin([dest_state, *HIGHLIGHT])]
    others.plot(ax=ax, color=STATE_FILL, edgecolor=STATE_EDGE, linewidth=0.5)
    for hn, hc in HIGHLIGHT.items():
        g = frames_geo[frames_geo.name == hn]
        g.plot(ax=ax, color=hc, alpha=0.45, edgecolor="none", zorder=2)
        g.plot(ax=ax, facecolor="none", edgecolor=hc, linewidth=1.4, zorder=2)
        px, py = states.loc[hn, "pt"].x, states.loc[hn, "pt"].y
        ox, oy = cfg["highlight_states"][hn].get("label_offset", [0.0, -0.08])
        ax.annotate(hn, xy=(px, py), xytext=(px + ox * (xmax - xmin), py + oy * (ymax - ymin)),
                    ha="center", va="center", fontsize=9.5, weight="bold", color=INK, zorder=7,
                    arrowprops=dict(arrowstyle="-", color=hc, lw=0.9, shrinkB=6),
                    path_effects=[withStroke(linewidth=3, foreground=SURFACE)])
    before = len(ax.collections)
    DEST = C["destination"]
    DEST_DARK = tuple(np.array(matplotlib.colors.to_rgb(DEST)) * 0.75)
    DEST_LIGHT = tuple(np.array(matplotlib.colors.to_rgb(DEST)) * 0.35 + 0.65)      # pale violet before arrivals
    frames_geo[frames_geo.name == dest_state].plot(ax=ax, color=DEST_LIGHT, edgecolor=DEST_DARK, linewidth=1.2)
    dest_coll = ax.collections[before]                 # recolored as responses arrive

    plain = [arcs[n] for n in arcs if n not in HIGHLIGHT]
    marked = [n for n in HIGHLIGHT if n in arcs]
    if marked:
        ax.add_collection(LineCollection([arcs[n] for n in marked], colors=[HIGHLIGHT[n] for n in marked],
                                         linewidths=1.0, alpha=0.35, zorder=1))
    if plain:
        ax.add_collection(LineCollection(plain, colors=ARC_GUIDE, linewidths=0.6, zorder=1))

    ax.annotate(dest["label"], xy=tuple(dest_xy),
                xytext=(dest_xy[0] + 0.16 * (xmax - xmin), dest_xy[1] + 0.20 * (ymax - ymin)),
                ha="left", va="center", fontsize=11, color=DEST_DARK, weight="bold", zorder=7,
                arrowprops=dict(arrowstyle="-", color=DEST_DARK, lw=0.8, shrinkB=10),
                path_effects=[withStroke(linewidth=3, foreground=SURFACE)])
    ax.scatter([dest_xy[0]], [dest_xy[1]], s=46, facecolor=SURFACE, edgecolor=DEST_DARK,
               linewidths=1.6, zorder=8)

    legend_y = draw_title(fig, cfg.get("title", ""), INK)
    draw_legend(fig, legend_items, legend_y, INK2)                 # same legend as the bar chart
    # Static line, the same people as the survey results page
    fig.text(0.5, 0.055, SUMMARY, ha="center", va="center", fontsize=14, color=INK, weight="bold")

    glow = ax.scatter([dest_xy[0]], [dest_xy[1]], s=0, color=DEST, alpha=0.0, zorder=3, linewidths=0)
    trail_scats = [ax.scatter([], [], s=0, color=BLUE, zorder=5, linewidths=0) for _ in range(TRAIL)]
    head = ax.scatter([], [], s=0, color=BLUE_DARK, zorder=6, linewidths=0)

    light = np.array(DEST_LIGHT)
    deep = np.array(matplotlib.colors.to_rgb(DEST))

    # ---- render frames ----
    pil_frames = []
    for fi in range(NF):
        t = fi / FPS
        for j, sc in enumerate([head] + trail_scats):
            tj = t - j / FPS
            xs, ys, ss, cs = [], [], [], []
            for pi, (n, s, w) in enumerate(particles):
                u = (tj - s) / TRAVEL
                if 0 <= u <= 1:
                    pts = arcs[n]
                    idx = ease(u) * (len(pts) - 1)
                    i0 = int(idx)
                    f = idx - i0
                    p = pts[i0] if i0 >= len(pts) - 1 else pts[i0] * (1 - f) + pts[i0 + 1] * f
                    xs.append(p[0])
                    ys.append(p[1])
                    ss.append(28 if j == 0 else 22 * (1 - j / (TRAIL + 1)) ** 1.4)
                    cs.append(p_col_dark[pi] if j == 0 else p_col[pi])
            sc.set_offsets(np.c_[xs, ys] if xs else np.empty((0, 2)))
            sc.set_sizes(np.array(ss) if ss else np.array([]))
            sc.set_facecolor(np.array(cs) if cs else np.empty((0, 3)))
            sc.set_alpha(1.0 if j == 0 else 0.55 * (1 - j / (TRAIL + 1)))

        arrived = arrival <= t
        frac = arrived.mean() if len(arrived) else 1.0
        dest_coll.set_facecolor(tuple(light + (deep - light) * frac))
        pulse = (((t - arrival) >= 0) & ((t - arrival) < 0.18)).sum()
        glow.set_sizes([900 + 200 * min(pulse, 4)])
        glow.set_alpha(0.10 + 0.06 * min(pulse, 4))
        fig.canvas.draw()
        pil_frames.append(Image.fromarray(np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()))

    # ---- save ----
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    pil_frames[-1].save(out_png)
    all_frames = pil_frames + [pil_frames[-1]] * int(FPS * A["hold_s"])

    # One shared color palette keeps the file small and flicker-free
    sample = [pil_frames[i] for i in np.linspace(0, NF - 1, 8).astype(int)]
    mosaic = Image.new("RGB", (W_PX, H_PX * len(sample)))
    for i, im in enumerate(sample):
        mosaic.paste(im, (0, i * H_PX))
    n_colors = IMG["gif_colors"]
    palette = mosaic.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
    q = [f.quantize(colors=n_colors, palette=palette, dither=Image.Dither.NONE) for f in all_frames]
    q[0].save(out_gif, save_all=True, append_images=q[1:], duration=int(1000 / FPS),
              loop=0, optimize=True, disposal=1)
    plt.close(fig)

    size_mb = os.path.getsize(out_gif) / 1e6
    print(f"Wrote {out_gif}  ({len(q)} frames, {size_mb:.2f} MB)")
    print(f"Wrote {out_png}")
    stamp_results_page(resolve(paths["results_json"]))
    if size_mb > 5:
        print("WARNING: the GIF is over 5 MB. Lower image.gif_colors / image.dpi or animation.fps in SETTINGS.")
    return counts