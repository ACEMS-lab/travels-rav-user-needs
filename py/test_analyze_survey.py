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
from py.appendix import write_appendix
from py.clean import (apply_approved, apply_exclusions, load_rural_zips, load_zip_states, quality_residents, review_mask,
                      skipped_summary, states_from_zip, uniform_grids, weak_answer, write_review_flags, zip5)
from py.generate_animation import SETTINGS as MAP_SETTINGS, bar_rows, filter_responses, merge, state_palette
from py.load_responses import HAS_IP_COLUMN, _read, check_choice_text, recode_seen_unanswered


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


def audit_residents():
    # Invented rows covering each audit rule; ResponseIds and ZIPs are made up
    return pd.DataFrame({
        "ResponseId": [f"R_{i}" for i in range(9)],
        "E1":  ["Yes", "Yes", "Yes", None, "No", "Yes", "Yes", "Yes", "Yes"],
        "E2b": [None, None, None, None, None, "No", None, None, None],
        "E3":  ["12345.0", "2881", "12345", "12345", "12345", "12345", "12345", "99999", "12345"],
        "E4":  ["Small town", "Rural area or countryside", "Urban or city area", "Small town", "Small town",
                "Small town", None, "Small town", "Small town"],
        "Q10_1": ["A", "B", None, "A", "A", "A", "A", "A", None],
        "Q10_2": ["A", "C", None, "A", "A", "A", "A", "A", None],
        "Q23": ["text", None, None, None, None, None, None, None, None],
        "Duration (in seconds)": [600, 120, 50, 600, 600, 600, 200, 600, 600],
    })


def test_audit_eligibility_rules_in_order():
    rules = {"adults_only": True, "rural_zip_only": True, "drop_unknown_proxy": True,
             "community_screen": True, "substantive_only": True}
    report = {}
    kept = eligible_residents(audit_residents(), rules, report, rural_zips={"12345", "02881"})
    # R_3 blank E1, R_4 under 18, R_7 ZIP not rural, R_5 E2b No, R_2 urban, R_8 nothing from Q10_1 on
    assert list(kept["ResponseId"]) == ["R_0", "R_1", "R_6"]
    assert [r["removed"] for r in report["screening"]["steps"]] == [2, 1, 1, 1, 1]
    assert report["screening"]["zip_list_applied"]
    # without the ZIP list the ZIP rule is skipped, not failed
    report = {}
    eligible_residents(audit_residents(), rules, report, rural_zips=None)
    assert not report["screening"]["zip_list_applied"] and len(report["screening"]["steps"]) == 4


def test_zip_codes_are_normalised_to_five_digits():
    assert list(zip5(pd.Series(["12010.0", "2881", " 53201 ", "abc", None]))) == ["12010", "02881", "53201", pd.NA, pd.NA]


def test_exclusion_list_and_identical_grids():
    df = audit_residents()
    kept, counts = apply_exclusions(df, {"R_1": "zip", "R_2": "quality", "R_x": "pilot"}, "test")
    assert len(kept) == 7 and counts == {"removed": 2, "by_reason": {"zip": 1, "quality": 1}}
    assert apply_exclusions(df, None, "test") == (df, None)
    grid = pd.DataFrame({f"{g}_{i}": ["X"] * 3 for g in ("Q10", "Q11", "Q12", "Q20") for i in (1, 2)})
    grid.loc[1, ["Q11_2", "Q12_2", "Q20_2"]] = "Y"    # only Q10 identical
    grid.loc[2, "Q10_1"] = None                       # Q10 not fully answered: not counted as identical
    assert list(uniform_grids(grid, ["Q10", "Q11", "Q12", "Q18", "Q20"])) == [4, 1, 3]


def test_weak_open_answers():
    weak = [None, "", "n/a", "N/A.", "None", "idk", "I don’t know", "ok", "sdfgh", "xx", "jjjjj", "no"]
    real = ["safety", "Doctor visits", "Getting to work on time", "cost"]
    assert all(weak_answer(v) for v in weak), [v for v in weak if not weak_answer(v)]
    assert not any(weak_answer(v) for v in real), [v for v in real if weak_answer(v)]


def quality_residents_df():
    # a: all weak + very fast; b: all weak + fast + 3 identical grids; c: all weak + fast but only 1 grid;
    # d: the same weak answer three times + all 5 grids identical (slow); e: real answers + fast + 5 grids
    grids = {f"{g}_{i}": ["X"] * 5 for g in ("Q10", "Q11", "Q12", "Q18", "Q20") for i in (1, 2)}
    df = pd.DataFrame({"ResponseId": list("abcde"),
                       "Duration (in seconds)": [100, 200, 200, 900, 150],
                       "Q21": ["n/a", "idk", "none", "no", "wheelchair lift"],
                       "Q22": ["n/a", None, "no", "no", "rides to the clinic"],
                       "Q23": ["n/a", "ok", "nothing", "no", "talk to tribal leaders"], **grids})
    df.loc[2, ["Q11_2", "Q12_2", "Q18_2", "Q20_2"]] = "Y"
    return df


def test_quality_rules_remove_only_combined_signs():
    df = quality_residents_df()
    report = {}
    kept = quality_residents(df, report)
    assert list(kept["ResponseId"]) == ["c", "e"]       # one sign alone (fast, or 5 grids) is not enough
    assert [s["removed"] for s in report["quality"]["steps"]] == [1, 1, 1]
    flag, m = review_mask(kept)
    assert list(m["weak"]) == [3, 0] and list(flag) == [False, True]   # e: very fast, listed for review
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "review.csv"
        assert write_review_flags(kept, path) == 1
        text = path.read_text(encoding="utf-8")
    assert "wheelchair" not in text and "clinic" not in text and "e," in text


def test_pilot_responses_before_the_cut_off():
    from py.clean import PILOT_BEFORE
    df = pd.DataFrame({"StartDate": ["2026-10-20 14:16:00", "2026-10-26 14:47:00", "2026-10-26 14:57:00"]})
    report = {}
    kept = eligible_residents(df, {"drop_pilot": True}, report)
    assert PILOT_BEFORE == "2026-10-26 14:50" and len(kept) == 1 and report["screening"]["steps"][0]["removed"] == 2


def test_rural_zip_list_read_from_the_hrsa_excel_file():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "content" / "response"
        folder.mkdir(parents=True)
        pd.DataFrame({"ZIP_CODE": ["02881", "12010"], "STATE": ["RI", "NY"]}).to_excel(
            folder / "forhp-eligible-zips.xlsx", index=False)
        assert load_rural_zips(tmp) == {"02881", "12010"}
        assert load_rural_zips(Path(tmp) / "elsewhere") is None
        # the USDA RUCA file lists every ZIP; only primary codes 4-10 count, and it is used before FORHP
        pd.DataFrame({"ZIPCode": ["53201", "53115", "02881", "00001", "99999"],
                      "PrimaryRUCA": ["1", "4", "7", "10", "99"]}).to_csv(folder / "ruca-2020-zip.csv", index=False)
        assert load_rural_zips(tmp) == {"53115", "02881", "00001"}


def test_appendix_reports_screening_counts_only():
    rules = {"adults_only": True, "drop_unknown_proxy": True, "community_screen": True, "substantive_only": True}
    df = audit_residents().assign(secret=[f"free text {i}" for i in range(9)])
    report = {}
    kept = eligible_residents(df, rules, report)
    quality_residents(quality_residents_df(), report)
    report["quality"]["flagged_for_review"] = 1
    sc = report["screening"]
    assert sc["answers"]["E1"] == {"Yes": 7, "No": 1, "(blank)": 1}
    generated = {"updated": "2026-01-01", "summary": {"residents": len(kept), "providers": 0, "states": 0},
                 "cleaning": {"resident": {"rows_in_file": 12, "kept": 9, "steps": [], "exclusions": None,
                                           "screening_removed": 9 - len(kept), "quality_removed": 3,
                                           "analyzed": len(kept), "screening": sc, "quality": report["quality"]}},
                 "figures": []}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "appendix.md"
        write_appendix(path, generated, rules)
        text = path.read_text(encoding="utf-8")
    assert f"| **Removed in total** | **−{9 - len(kept)}** |  |" in text
    assert "so the ZIP rule was not applied" in text and "not found, not applied" in text
    assert "## 3. Response quality" in text and "| **Removed in total** | **−3** |  |" in text
    assert "Low quality (see section 3)" in text
    for leak in ("free text", "secret", "R_", "12345", "wheelchair", "clinic", "tribal leaders"):
        assert leak not in text, leak


def test_seen_but_unanswered_codes_become_blanks_and_are_counted():
    df = pd.DataFrame({"Progress": ["100", "0", "100"],                 # a real 0%, not a code
                       "E1": ["Yes", "-99", "No"],
                       "Q5": ["Bus,Train", "0", "-99"],                  # multi-select: 0 = nothing ticked
                       "Q7": ["0", "1–2", "-99"],                       # "0 trips" is a real answer
                       "E3": ["53201", "0", "12345"],                    # numbers: 0 stays
                       "Q5_9_TEXT": ["-99", "words", None],              # text boxes are recoded, not counted
                       "Q9": [None, None, "Car"]})                       # not shown to the first two
    out = recode_seen_unanswered(df)
    assert list(out["Progress"]) == ["100", "0", "100"] and list(out["E3"]) == ["53201", "0", "12345"]
    assert out["E1"].isna().tolist() == [False, True, False] and out["Q5"].isna().tolist() == [False, True, True]
    assert out["Q7"].tolist()[:2] == ["0", "1–2"] and out["Q7"].isna().tolist() == [False, False, True]
    assert out["Q5_9_TEXT"].isna().tolist() == [True, False, True]
    assert list(out["QuestionsSeen"]) == [4, 4, 5] and list(out["SeenUnanswered"]) == [0, 2, 2]
    summary = skipped_summary(out)
    assert summary["by_number_skipped"]["0"] == 1 and summary["by_number_skipped"]["1–2"] == 2
    assert summary["half_or_more_skipped"] == 1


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
        cfg = dict(SETTINGS, min_n=5, min_cell=5)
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
        cfg = merge(SETTINGS, {"min_cell": 5, "paths": {"map_shapes": str(Path(tmp) / "us-states-svg.json")}})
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
                            dict(SETTINGS, min_n=10, min_cell=5), Path(tmp))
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
    value, label, grand = bar_rows(by_group, dict(MAP_SETTINGS, min_cell=5))
    assert grand == 98
    assert value["Texas"] == 40 and label["Texas"].startswith("40 ")      # no hidden group: the total
    assert value["Wisconsin"] == 24                                       # 15 + 9, both shown
    assert value["Illinois"] == 30 and label["Illinois"] == "30 + <5"     # providers 2: not drawn, not added
    assert value["Alaska"] == 0 and label["Alaska"] == "<5"
    assert not any(str(n) in label[s] for s, n in (("Illinois", 32), ("Alaska", 2)))


def test_no_threshold_shows_exact_small_counts():
    by_group = {"resident": {"Oklahoma": 41, "Alaska": 2}, "service_provider": {"Oklahoma": 4}}
    value, label, grand = bar_rows(by_group, dict(MAP_SETTINGS, min_cell=1))
    assert value["Oklahoma"] == 45 and "<" not in label["Oklahoma"]
    assert value["Alaska"] == 2 and "<" not in label["Alaska"]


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


def test_resident_state_comes_from_the_reported_zip():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "content" / "response"
        folder.mkdir(parents=True)
        pd.DataFrame({"ZIPCode": ["37010", "2881", "99999"], "State": ["TN", "RI", "GU"],
                      "PrimaryRUCA": ["4", "1", "10"]}).to_csv(folder / "ruca-2020-zip.csv", index=False)
        lookup = load_zip_states(tmp)
        assert load_zip_states(Path(tmp) / "elsewhere") is None
    assert lookup["37010"] == "Tennessee" and lookup["02881"] == "Rhode Island" and pd.isna(lookup["99999"])
    df = pd.DataFrame({"E3": ["37010", "02881.0", None, "12345", "99999"]})
    names = states_from_zip(df, lookup)
    assert list(names.dropna()) == ["Tennessee", "Rhode Island"] and names.isna().sum() == 3


def test_approved_list_picks_rows_by_record_number_and_checks_the_aid():
    raw = pd.DataFrame({"aid": ["a1", "a2", "a3", "a4"], "Q4": ["x", "y", "z", "w"]})
    approved = pd.DataFrame({"aid": ["a4", "a2"], "source_record": ["4", "2"]})
    assert list(apply_approved(raw, approved)["aid"]) == ["a2", "a4"]
    for bad in (pd.DataFrame({"aid": ["a3"], "source_record": ["2"]}),      # aid differs: another export
                pd.DataFrame({"aid": ["a9"], "source_record": ["9"]})):     # row not in this export
        try:
            apply_approved(raw, bad)
            raise AssertionError("should stop")
        except SystemExit:
            pass


if __name__ == "__main__":
    tests = [f for name, f in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"{len(tests)} tests passed")
