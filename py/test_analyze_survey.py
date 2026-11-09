"""
test_analyze_survey.py  -  checks the counting and small-group rules on made-up data.

Run from the project root:   python -m py.test_analyze_survey
(also works with pytest). No real responses are read.
"""
import json
import tempfile
from pathlib import Path

import pandas as pd

from py.analyze_survey import (compare_rows, completion_minutes, count_grid, count_multi, count_single, eligible_residents,
                               grid_columns, item_label, make_compare, make_simple, make_states, round_down_label, SETTINGS,
                               state_map_counts, summary_counts,
                               suppress, write_page_json)
from py.generate_animation import SETTINGS as MAP_SETTINGS, bar_rows, filter_responses, merge, state_palette
from py.load_responses import HAS_IP_COLUMN, _read, check_choice_text


def dummy_residents():
    # Same column names and answer formats as the Qualtrics export, invented values
    return pd.DataFrame({
        "Finished": ["True"] * 12,
        "Status": ["IP Address"] * 12,
        "E1": ["Yes"] * 11 + ["No"],
        "E2b": [None] * 10 + ["No", None],
        "Q4": ["Never"] * 6 + ["Often"] * 3 + ["Very often"] * 2 + [None],
        "Q5": ["Medical appointments,Work"] * 6 + ["Work"] * 4 + ["None of above", None],
        "Q10_1": ["Essential"] * 7 + ["Not important"] * 5,
        "Q10_2": ["Very important"] * 3 + ["Slightly important"] * 9,
        "Q10_10": ["Essential"] * 12,
        "Q5_9_TEXT": ["free text"] * 12,
    })


def test_eligibility_drops_minors_and_unknown_proxies():
    kept = eligible_residents(dummy_residents(), {"adults_only": True, "drop_unknown_proxy": True})
    assert len(kept) == 10


def test_single_keeps_order_and_counts_answered_only():
    r = count_single(dummy_residents()["Q4"], order=["Never", "Rarely", "Often", "Very often"])
    assert r["n"] == 11
    assert [x["label"] for x in r["rows"]] == ["Never", "Often", "Very often"]


def test_single_small_answers_merge_into_other_until_safe():
    r = count_single(dummy_residents()["Q4"], order=["Never", "Often", "Very often"])
    safe = suppress(r, "single", min_cell=5)
    # "Very often" (2) is too small; "Other" would still be 2, so "Often" (3) joins it -> Other = 5
    assert [(x["label"], x["count"]) for x in safe["rows"]] == [("Never", 6), ("Other", 5)]
    assert safe["hidden"] == 2


def test_single_hides_other_that_cannot_reach_threshold():
    r = {"n": 3, "rows": [{"label": "A", "count": 2, "n": 3}, {"label": "B", "count": 1, "n": 3}]}
    assert suppress(r, "single", min_cell=5)["rows"] == []


def test_multi_splits_commas_and_excludes():
    r = count_multi(dummy_residents()["Q5"], exclude=["None of above"])
    assert r["n"] == 11
    assert {x["label"]: x["count"] for x in r["rows"]} == {"Work": 10, "Medical appointments": 6}
    assert r["excluded"] == {"None of above": 1}


def test_multi_hides_small_options():
    r = {"n": 20, "rows": [{"label": "A", "count": 9, "n": 20}, {"label": "B", "count": 4, "n": 20}]}
    safe = suppress(r, "multi", min_cell=5)
    assert [x["label"] for x in safe["rows"]] == ["A"] and safe["hidden"] == 1


def test_grid_columns_numeric_order_and_labels():
    df = dummy_residents()
    assert grid_columns(df, "Q10_") == ["Q10_1", "Q10_2", "Q10_10"]
    book = {"Q10_1": "How important ... the following? - Phone-based booking"}
    assert item_label("Q10_1", book) == "Phone-based booking"
    r = count_grid(df, "Q10_", ["Very important", "Essential"], book)
    assert [x["count"] for x in r["rows"]] == [7, 3, 12]


def test_compare_marks_small_side():
    res = {"n": 100, "rows": [{"label": "Medical appointments", "count": 40, "n": 100}]}
    sp = {"n": 20, "rows": [{"label": "Medical", "count": 3, "n": 20}]}
    row = compare_rows(res, sp, [["Medical", "Medical appointments", "Medical"]], min_cell=5)[0]
    assert row["resident"]["pct"] == 40.0
    assert row["service_provider"]["pct"] is None and row["service_provider"]["count"] is None


def test_published_figure_has_no_free_text_or_small_counts():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = dict(SETTINGS, min_n=5)
        cfg["paths"] = dict(SETTINGS["paths"])
        spec = {"id": "test-q5", "section": "residents", "kind": "multi", "survey": "resident",
                "column": "Q5", "title": "Test", "exclude": ["None of above"]}
        fig = make_simple(spec, {"resident": dummy_residents()}, {}, cfg, Path(tmp))
        text = json.dumps(fig)
        assert "free text" not in text
        assert all(row[2] >= 5 for row in fig["table"]["rows"])
        assert (Path(tmp) / "test-q5.png").exists()


def test_completion_minutes_from_start_and_end():
    df = pd.DataFrame({"StartDate": ["2026-09-01 10:00:00", "2026-09-01 10:00:00", "2026-09-01 10:00:00", "bad"],
                       "EndDate":   ["2026-09-01 10:06:00", "2026-09-01 10:12:00", "2026-09-01 12:00:00", "2026-09-01 10:05:00"]})
    t = completion_minutes(df)
    assert t["n"] == 3                       # the unreadable date is skipped
    assert (t["min"], t["median"], t["max"]) == (6.0, 12.0, 120.0)
    assert completion_minutes(pd.DataFrame({"x": [1]})) is None


def dummy_locations(points):
    """Made-up responses at (lat, lon, how many) points. The odd decimals make leaks easy to search for."""
    rows = [(lat + i * 0.0001, lon) for lat, lon, n in points for i in range(n)]
    return pd.DataFrame({"Finished": ["True"] * len(rows), "Status": ["IP Address"] * len(rows),
                         "LocationLatitude": [r[0] for r in rows], "LocationLongitude": [r[1] for r in rows]})


def test_state_map_counts_hide_small_counts_and_unsafe_totals():
    results = {
        "resident": {"rows": [{"label": "Texas", "count": 12}, {"label": "Ohio", "count": 3},
                              {"label": "Iowa", "count": 3}, {"label": "Utah", "count": 2},
                              {"label": "Wisconsin", "count": 6}]},
        "service_provider": {"rows": [{"label": "Texas", "count": 2}, {"label": "Iowa", "count": 3},
                                      {"label": "Utah", "count": 2}, {"label": "Wisconsin", "count": 7}]},
    }
    rows = {r["name"]: r for r in state_map_counts(results, ["resident", "service_provider"], 5)}
    assert len(rows) == 51 and rows["Texas"]["code"] == "TX"
    assert (rows["Wisconsin"]["resident"], rows["Wisconsin"]["service_provider"], rows["Wisconsin"]["total"]) == (6, 7, 13)
    # one side hidden: the total would give it back (14 - 12 = 2), so it is hidden too
    assert (rows["Texas"]["resident"], rows["Texas"]["service_provider"], rows["Texas"]["total"]) == (12, None, None)
    assert (rows["Ohio"]["resident"], rows["Ohio"]["service_provider"], rows["Ohio"]["total"]) == (None, 0, None)
    # both sides hidden: the total is shown only if it reaches 5 itself
    assert rows["Iowa"]["total"] == 6 and rows["Utah"]["total"] is None
    assert (rows["Maine"]["resident"], rows["Maine"]["total"]) == (0, 0)


def test_state_map_figure_has_no_coordinates_or_small_counts():
    frames = {"resident": dummy_locations([(30.2671, -97.7431, 12), (39.9612, -82.9988, 3), (43.0731, -89.4012, 6)]),
              "service_provider": dummy_locations([(43.0389, -87.9065, 7), (30.2671, -97.7431, 2)])}
    with tempfile.TemporaryDirectory() as tmp:
        cfg = merge(SETTINGS, {"paths": {"map_shapes": str(Path(tmp) / "us-states-svg.json")}})
        spec = {"id": "test-states", "section": "respondents", "kind": "states", "title": "Test"}
        fig = make_states(spec, frames, {"lat": "LocationLatitude", "lon": "LocationLongitude"}, cfg, Path(tmp))
        text = json.dumps(fig)
        shapes = (Path(tmp) / "us-states-svg.json").read_text(encoding="utf-8")
        assert (Path(tmp) / "test-states.png").exists()
    for leak in ("30.267", "-97.743", "39.961", "43.073", "43.038", "Latitude", "Longitude"):
        assert leak not in text and leak not in shapes
    states = {s["name"]: s for s in fig["map"]["states"]}
    assert (states["Texas"]["resident"], states["Texas"]["service_provider"]) == (12, None)
    assert states["Ohio"]["resident"] is None and states["Wisconsin"]["service_provider"] == 7
    shown = [s[g] for s in fig["map"]["states"] for g in ("resident", "service_provider", "total")]
    assert all(v is None or v == 0 or v >= 5 for v in shown)
    assert len(json.loads(shapes)["states"]) == 51


def test_states_label_rounds_down_to_five():
    assert [round_down_label(n) for n in (43, 38, 40, 5, 4, 0)] == ["40+", "35+", "40+", "5+", "4", "0"]


def test_summary_counts_states_people_and_skips_dc_and_puerto_rico():
    # Austin TX, Columbus OH, Madison WI, Washington DC, San Juan PR (invented responses)
    frames = {"resident": dummy_locations([(30.2671, -97.7431, 3), (39.9612, -82.9988, 1), (38.8951, -77.0364, 2),
                                           (18.4655, -66.1057, 1)]),
              "service_provider": dummy_locations([(43.0731, -89.4012, 2)])}
    s = summary_counts(frames, {"lat": "LocationLatitude", "lon": "LocationLongitude"}, SETTINGS)
    assert s == {"residents": 7, "providers": 2, "states": 3, "states_label": "3"}


def dummy_cleaning_rows():
    # One invented row per problem, plus two good ones. IPs are documentation addresses (RFC 5737).
    return pd.DataFrame({
        "Status":              ["0", "0", "1", "Survey Preview", "0", "0", "0", "8"],
        "Finished":            ["True", "True", "True", "True", "False", "True", "True", "True"],
        "Progress":            ["100", "100", "100", "100", "40", "100", "100", "100"],
        "HasIPAddress":        [True, True, False, False, True, False, True, True],
        "DistributionChannel": ["anonymous", "anonymous", "preview", "preview", "anonymous", "anonymous", "email",
                                "anonymous"],
    })


def test_cleaning_removes_previews_partials_missing_ip_and_other_channels():
    report = {}
    flt = {"drop_preview_and_spam": True, "finished_only": True, "full_progress_only": True,
           "require_ip": True, "channel": "anonymous"}
    kept = filter_responses(dummy_cleaning_rows(), "test", flt, report)
    assert list(kept.index) == [0, 1]
    assert report["rows_in_file"] == 8 and report["kept"] == 2
    removed = {s["rule"]: s["removed"] for s in report["steps"]}
    assert removed == {"survey preview, test or spam (Status)": 3,    # numeric 1, text preview, numeric 8 (spam)
                       "not finished (Finished)": 1,
                       "progress below 100% (Progress)": 0,           # the unfinished row already went
                       "no IP address recorded": 1,
                       "distribution channel not \"anonymous\"": 1}
    totals = {s["rule"]: s["fail_in_total"] for s in report["steps"]}
    assert totals["no IP address recorded"] == 3 and totals["progress below 100% (Progress)"] == 1


def test_loader_keeps_only_a_yes_no_for_the_ip_address():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "x.csv"
        # Qualtrics layout: column names, question text, import IDs, then the answers
        path.write_text("IPAddress,RecipientEmail,Q1\nIP Address,Email,Question 1\n{},{},{}\n"
                        "192.0.2.10,a@example.com,Yes\n,,No\n", encoding="utf-8")
        df = _read(path)
    assert "IPAddress" not in df.columns and "RecipientEmail" not in df.columns
    assert list(df[HAS_IP_COLUMN]) == [True, False]
    assert "192.0.2.10" not in df.to_csv()


def test_number_coded_export_stops_the_run():
    check_choice_text(pd.DataFrame({"E1": ["Yes", "No", None]}), "resident", "E1")        # text: fine
    try:
        check_choice_text(pd.DataFrame({"E1": ["23", "24", None]}), "resident", "E1")
    except SystemExit as stop:
        assert "Use choice text" in str(stop)
    else:
        raise AssertionError("a number-coded export was not caught")


def test_compare_gives_combined_resident_and_provider_figures():
    spec = next(c for c in SETTINGS["charts"] if c["id"] == "compare-trip-types")
    providers = pd.DataFrame({"Q6": ["Medical,Employment"] * 6 + ["Medical"] * 5 + ["Social services"] * 2})
    with tempfile.TemporaryDirectory() as tmp:
        figs = make_compare(spec, {"resident": dummy_residents(), "service_provider": providers}, {},
                            dict(SETTINGS, min_n=10), Path(tmp))
        assert [f["id"] for f in figs] == ["compare-trip-types", "compare-trip-types-resident", "compare-trip-types-provider"]
        assert all((Path(tmp) / Path(f["image"]).name).exists() for f in figs)
    assert [f["views"] for f in figs] == [["both"], ["resident"], ["service_provider"]]
    assert [f["groups"] for f in figs] == [["resident", "service_provider"], ["resident"], ["service_provider"]]
    res, prov = figs[1]["table"]["rows"], figs[2]["table"]["rows"]
    # same topics in every version; residents: Medical 6 of 11, Work 10 of 11; providers: Social services only 2 -> "<5"
    assert [r[0] for r in res] == [r[0] for r in prov] == [p[0] for p in spec["pairs"]]
    assert dict((r[0], r[2]) for r in res)["Medical"] == 6 and dict((r[0], r[1]) for r in prov)["Social / government services"] == "<5"
    assert all(c == "<5" or c == 0 or c >= 5 for f in figs[1:] for c in (r[2] for r in f["table"]["rows"]))


def test_main_page_bars_never_reveal_a_small_group():
    by_group = {"resident": {"Texas": 40, "Illinois": 30, "Alaska": 2, "Wisconsin": 15},
                "service_provider": {"Illinois": 2, "Wisconsin": 9}}
    value, label, grand = bar_rows(by_group, MAP_SETTINGS)
    assert grand == 98
    assert value["Texas"] == 40 and label["Texas"].startswith("40 ")      # no hidden group: the total
    assert value["Wisconsin"] == 24                                       # 15 + 9, both shown
    assert value["Illinois"] == 30 and label["Illinois"] == "30 + <5"     # providers 2: not drawn, not added
    assert value["Alaska"] == 0 and label["Alaska"] == "<5"
    assert not any(str(n) in label[s] for s, n in (("Illinois", 32), ("Alaska", 2)))


def test_animation_and_bar_chart_share_one_palette():
    totals = {f"State {i}": 100 - i for i in range(20)}
    totals.update({"Georgia": 5, "Wisconsin": 50})
    color_of, top, legend = state_palette(totals, MAP_SETTINGS)
    C = MAP_SETTINGS["colors"]
    assert len(top) == MAP_SETTINGS["bar_chart"]["top_n"] and "Georgia" not in top
    assert color_of("Georgia") == MAP_SETTINGS["highlight_states"]["Georgia"]["color"]
    assert color_of("Wisconsin") == C["destination"]
    assert color_of("State 0") == C["top_states"] and color_of("State 19") == C["other_states"]
    assert [n for n, _ in legend][-2:] == ["Top 15 states", "Other states"]


def test_page_json_keeps_hand_written_text():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "page.json"
        path.write_text(json.dumps({"title": "Kept", "generated": {"old": 1}}), encoding="utf-8")
        write_page_json(path, {"figures": []})
        page = json.loads(path.read_text(encoding="utf-8"))
        assert page == {"title": "Kept", "generated": {"figures": []}}


if __name__ == "__main__":
    tests = [f for name, f in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"{len(tests)} tests passed")
