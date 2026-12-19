"""
appendix.py  -  writes appendix.md: how the responses were cleaned and what is left, in numbers.

    write_appendix(path, generated, eligibility)

Called by py/analyze_survey.py at the end of every run, so the appendix always matches the figures.
Everything in it comes from the "generated" summary (counts only): no rows, answers or locations.
"""
from py.clean import PILOT_BEFORE, SCREENING_QUESTIONS

GROUP_TITLE = {"resident": "Residents", "service_provider": "Service providers"}


def fmt(v):
    return "<5" if v is None else f"{v:,}"


def table(header, rows, right=()):
    """A Markdown table; columns whose index is in `right` are right-aligned."""
    out = ["| " + " | ".join(header) + " |",
           "|" + "|".join("---:" if i in right else "---" for i in range(len(header))) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return out


def removed(n):
    return f"−{n:,}" if n else "0"


def cleaning_section(cleaning):
    lines = ["## 1. How the responses were cleaned", "",
             "Both pages of the website count the same responses (rules in `py/clean.py`). "
             "The rules run in the order below. **Removed** is how many rows that rule took out after the "
             "earlier rules had run; **fail in total** is how many rows fail it on their own "
             "(the rules overlap, so these do not add up).", ""]
    for g, rep in cleaning.items():
        if not rep:
            continue
        lines += [f"### {GROUP_TITLE.get(g, g)}", ""]
        rows = [["Rows in the export file", fmt(rep["rows_in_file"]), ""]]
        rows += [[s["rule"], removed(s["removed"]), f"{s['fail_in_total']:,}"] for s in rep["steps"]]
        rows += [["**Completed responses**", f"**{rep['kept']:,}**", ""]]
        ex = rep.get("exclusions")
        if ex is None:
            rows += [["Audit exclusion list (`exclusions.csv` not found, not applied)", "–", ""]]
        else:
            why = ", ".join(f"{k} {v:,}" for k, v in ex["by_reason"].items())
            rows += [[f"On the audit exclusion list{f' ({why})' if why else ''}", removed(ex["removed"]), ""]]
        if "screening_removed" in rep:
            rows += [["Not eligible (see section 2)", removed(rep["screening_removed"]), ""]]
        if "quality_removed" in rep:
            rows += [["Low quality (see section 3)", removed(rep["quality_removed"]), ""]]
        a = rep.get("approved_list")
        if a:
            rows += [["Kept by the rules above", f"{a['by_rules']:,}", ""],
                     ["Final: Dr. Li's reviewed list of approved responses", f"{a['approved']:,}", ""]]
        rows += [["**Counted on the website**", f"**{rep['analyzed']:,}**", ""]]
        lines += table(["Step", "Rows", "Fail in total"], rows, right=(1, 2)) + [""]
        if a:
            lines += [f"**The review is complete.** The website counts exactly the {a['approved']:,} residents on "
                      f"Dr. Li's reviewed list (`content/response/{a['file']}`, private). The rules in sections 1–3 "
                      f"still run as a cross-check: they keep {a['by_rules']:,}, and {a['both']:,} of those are on "
                      f"the list. {a['rules_only']:,} kept by the rules were rejected on review, and "
                      f"{a['list_only']:,} that the rules would remove were approved on review. A reviewer reading "
                      "the answers decides cases the rules cannot (see section 3).", ""]
    return lines


def screening_section(screening, eligibility):
    if not screening:
        return []
    lines = ["## 2. Resident eligibility", "",
             "Following the project's response audit. Applied after section 1 and the exclusion list, to "
             f"{screening['rows_checked']:,} resident responses, in this order:", ""]
    rows = [[s["rule"], removed(s["removed"]), f"{s['fail_in_total']:,}"] for s in screening["steps"]]
    rows.append(["**Removed in total**", f"**{removed(sum(s['removed'] for s in screening['steps']))}**", ""])
    lines += table(["Rule", "Removed", "Fail in total"], rows, right=(1, 2)) + [""]
    notes = [f"**Pilot:** the audit removed 2 pilot responses. The two earliest finished responses (started before "
             f"{PILOT_BEFORE}) come before the soft launch, a cluster of responses from Oct 26 14:57. The cut-off is "
             "inferred from the dates and only approximates the audit: the pilot records were specific responses, "
             "and Dr. Li's reviewed list (section 1) is what counts.",
             "**Adult eligibility:** a blank E1 counts as unresolved, so it is not counted.",
             "**ZIP:** E3 (the ZIP code of the person the answers are about) must be rural by the USDA ERS 2020 "
             "ZIP code RUCA classification, the reference used in Dr. Li's analysis: primary RUCA code 4–6 "
             "(micropolitan), 7–9 (small town) or 10 (rural). Codes 1–3 are metropolitan. A ZIP that is "
             "not in the USDA file is not counted.",
             "**Community:** the survey ends after E4 for people in a suburban or urban area, and Qualtrics still "
             "records that as finished at 100%; the E4 rule removes them. The last rule (no answer from Q10_1 on) "
             "catches anyone else who reached the end without answering the main questions."]
    if not screening.get("zip_list_applied"):
        notes.append("**No rural ZIP list was found in `content/response/` (`rural_zips.csv`, "
                     "`ruca-2020-zip.csv` or `forhp-eligible-zips.xlsx`), so the ZIP rule was not applied.**")
    off = [k for k, on in eligibility.items() if not on]
    if off:
        notes.append(f"Switched off in `ELIGIBILITY`: {', '.join(off)}.")
    lines += [f"- {n}" for n in notes] + [""]

    lines += ["### All answers to the screening questions", "",
              "E2 decides the path: people answering about themselves skip E2a and E2b; people answering about "
              "both are asked E2a; people answering about someone else (or choosing that in E2a) are asked E2b. "
              "Blank means the question was not shown or was skipped. Counted before the eligibility rules.", ""]
    for col, answers in screening["answers"].items():
        lines += [f"**{col}** — {SCREENING_QUESTIONS[col]}", ""]
        rows = [[a.split(" (If ")[0], f"{n:,}"] for a, n in answers.items()]
        lines += table(["Answer", "Responses"], rows, right=(1,)) + [""]
    return lines


def quality_section(quality):
    if not quality:
        return []
    q = quality["settings"]
    texts, grids = ", ".join(q["texts"]), ", ".join(q["grids"])
    lines = ["## 3. Response quality", "",
             "A response can pass every eligibility rule and still not be a genuine answer: someone clicking "
             "through as fast as possible to reach the end. The project's response audit treats a resident response "
             "as **low quality** when it shows several of these signs together. No single sign is enough, because "
             "each one also happens in honest answers.", "",
             "### The three signs", "",
             f"1. **Weak open answers.** The survey has three open questions ({texts}): the person's biggest concern "
             "about autonomous vehicles, the most useful trip one could provide, and what researchers should "
             "understand before testing in rural or tribal communities. An answer is weak when it is blank; has "
             "fewer than 3 letters; is not made of real words (no vowels, or only one or two different letters, as "
             "in keyboard mashing); or is a non-answer such as “n/a”, “none”, “no”, "
             "“idk”, “not sure”, “nothing”, “ok” or “good”. "
             "A short real answer (“safety”, “doctor visits”) is not weak.",
             f"2. **Very short duration.** The time from opening to submitting the survey. The audit's thresholds "
             f"come from 484 seconds (about 8 minutes, the typical completion time): one third of it "
             f"({q['short_seconds']} s) and half of it ({q['max_seconds']} s).",
             f"3. **Identical answers across a rating grid** (“straight-lining”). The grids {grids} each "
             "ask the person to rate several items on the same scale. A grid counts as identical when every item "
             "was answered and all got the same rating.", "",
             "### Rules applied", "",
             "A response is removed when it meets any of these. The first two are the audit's combined rule; the "
             "third is one of the audit's review decisions, written as a rule.", ""]
    rows = [[f"{i}. {s['rule']}", removed(s["removed"]), f"{s['fail_in_total']:,}"]
            for i, s in enumerate(quality["steps"], 1)]
    rows.append(["**Removed in total**", f"**{removed(sum(s['removed'] for s in quality['steps']))}**", ""])
    lines += table(["Rule", "Removed", "Fail in total"], rows, right=(1, 2)) + [""]
    lines += [f"Checked on the {quality['rows_checked']:,} residents left after the eligibility rules.", "",
              "### Left for a person to decide", "",
              "The audit also removed responses that a reviewer judged on reading them, for example the same "
              "unfinished fragment repeated in all three open answers. That cannot be decided by a rule, so the "
              f"pipeline lists **{quality.get('flagged_for_review', 0):,}** counted residents for review: very fast "
              f"(under {q['short_seconds']} s, or under {q['max_seconds']} s with {q['min_uniform_grids']}+ "
              "identical grids) or the same text in all three open answers. The list is "
              "`content/response/review_flags.csv` (private: response IDs and these measures, no answers). "
              "Responses the reviewer rejects go into `content/response/exclusions.csv` with the reason `quality`, "
              "and are then removed in section 1.", "",
              "The open answers are read only to decide weak or not weak. They are not stored, printed or published.",
              ""]
    return lines


def skipped_section(cleaning):
    reps = {g: rep.get("skipped") for g, rep in cleaning.items() if rep and rep.get("skipped")}
    if not reps:
        return []
    groups = list(reps)
    labels = list(next(iter(reps.values()))["by_number_skipped"])
    lines = ["## 4. Questions seen but left unanswered", "",
             "The export marks a question that was shown but not answered (-99, or 0 for a multi-select "
             "question with nothing ticked), so a skip can be told apart from a question the survey never showed. "
             "These are counted among the responses counted on the website; charts leave the skips out of each "
             "question's n. Grid rows count as separate questions; open text boxes are not counted.", ""]
    rows = [[f"{lab} skipped"] + [f"{reps[g]['by_number_skipped'][lab]:,}" for g in groups] for lab in labels]
    rows.append(["Typical number of questions seen (median)"] + [f"{reps[g]['median_seen']:g}" for g in groups])
    rows.append(["Skipped half or more of the questions seen"] + [f"{reps[g]['half_or_more_skipped']:,}" for g in groups])
    lines += table(["Responses that…"] + [GROUP_TITLE.get(g, g) for g in groups], rows,
                   right=tuple(range(1, len(groups) + 1)))
    return lines + [""]


def times_section(times):
    if not times or not any(times.values()):
        return []
    lines = ["## 5. Time to complete the survey", "",
             "Minutes from start to end, among responses counted on the website. Someone who left the survey "
             "open and came back later has a very long time, so quote the median; the mean and the maximum "
             "are pulled up by those few cases. Residents are timed only if they reached question Q4.", ""]
    keys = [("n", "n"), ("min", "Min"), ("p25", "25%"), ("median", "Median"), ("p75", "75%"),
            ("p90", "90%"), ("max", "Max"), ("mean", "Mean")]
    rows = [[group.capitalize()] + [f"{t[k]:,}" for k, _ in keys] for group, t in times.items() if t]
    return lines + table(["Group"] + [h for _, h in keys], rows, right=tuple(range(1, len(keys) + 1))) + [""]


def states_section(figures, summary):
    fig = next((f for f in figures if f.get("map")), None)
    if not fig:
        return []
    m = fig["map"]
    groups = [g["id"] for g in m["groups"]]
    states = sorted(m["states"], key=lambda s: (-(s.get("total") or 0), s["name"]))
    lines = ["## 6. Responses by state", "",
             "Residents are counted in the state of the ZIP code they reported (E3), using the State column of "
             "the USDA ERS 2020 ZIP RUCA file, as in Dr. Li's analysis. Service providers are not asked for a ZIP, "
             "so they are placed by the approximate location of their internet connection, and a few may be "
             "counted in a neighbouring state. Responses are from "
             f"{summary.get('states', 0)} states (DC and Puerto Rico are listed when present, but not counted as states).", ""]
    rows = [[s["name"]] + [fmt(s.get(g, 0)) for g in groups] + [fmt(s.get("total"))]
            for s in states if s.get("total") != 0]
    lines += table(["State"] + [GROUP_TITLE.get(g, g) for g in groups] + ["Total"], rows,
                   right=tuple(range(1, len(groups) + 2)))
    return lines + [""]


def write_appendix(path, generated, eligibility):
    s = generated.get("summary", {})
    cleaning = generated.get("cleaning", {})
    total = s.get("residents", 0) + s.get("providers", 0)
    lines = ["# Appendix: survey response cleaning and counts", "",
             f"Generated by `python main.py` on {generated['updated']}. Do not edit by hand; it is rewritten on "
             "every run. Counts only: no individual responses.", "",
             f"**Counted on the website: {total:,} responses** "
             f"({s.get('residents', 0):,} residents + {s.get('providers', 0):,} service providers).", ""]
    lines += cleaning_section(cleaning)
    res = cleaning.get("resident", {})
    lines += screening_section(res.get("screening"), eligibility)
    lines += quality_section(res.get("quality"))
    lines += skipped_section(cleaning)
    lines += times_section(generated.get("completion_minutes"))
    lines += states_section(generated.get("figures", []), s)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
