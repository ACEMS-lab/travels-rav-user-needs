"""
clean.py  -  which survey responses are counted. Used by BOTH outputs, so the main page (animation and
bar chart, py/generate_animation.py) and the survey results page (py/analyze_survey.py) always count
exactly the same people.

    clean_responses(resident_df, service_provider_df)  ->  {"resident": df, "service_provider": df}, report

Steps, in order (each can be switched off in FILTER / ELIGIBILITY below):
  1. survey previews, tests and spam (Status)
  2. unfinished responses (Finished), progress below 100% (Progress)
  3. no IP address recorded, distribution channel not "anonymous"
  4. residents only: failed a screening question (under 18, or answering for someone they don't know well)
The report holds only counts (how many rows each step removed), never rows.
"""
import pandas as pd

# Rules run in this order; each removed count is printed and saved to survey_results.json
FILTER = {
    "drop_preview_and_spam": True,  # Status: previews, tests and spam (numeric codes or text, see STATUS_DROP_*)
    "finished_only": True,        # count only responses where Finished is True; False = include partials
    "full_progress_only": True,   # Progress must be 100 (%)
    "require_ip": True,           # drop rows with no IP address recorded (survey previews have none)
    "channel": "anonymous",       # DistributionChannel must be this (the public survey link); None = any
    "max_offshore_km": 60,        # (used when placing responses in states) a point this close to a state is snapped to it
}

# Small-group threshold for everything published: a category (or a group in a state) with fewer responses
# is combined into "Other" or shown as "<5", never as an exact number. Confirm with the project leads.
MIN_CELL = 5

# Resident screening questions. Rows answering "No" are not counted.
ELIGIBILITY = {
    "adults_only": True,          # E1: Are you 18 years of age or older?
    "drop_unknown_proxy": True,   # E2b: knows the other person's travel well enough to answer?
}

# Qualtrics "Status" codes that are not real responses. Exports can hold the number or the text:
# 1 Survey Preview, 2 Survey Test, 8 Spam, 9 Preview Spam, 12 Imported Spam, 16 Offline (spam check), 17 Offline preview
STATUS_DROP_CODES = {"1", "2", "8", "9", "12", "16", "17"}
STATUS_DROP_TEXT = "preview|test|spam"


def cleaning_steps(df, flt):
    """
    The cleaning rules as (description, keep-mask) pairs, in the order they are applied.
    Only rules that are switched on in flt, and whose column exists, are listed.
    """
    steps = []
    if flt.get("drop_preview_and_spam") and "Status" in df.columns:
        status = df["Status"].astype(str).str.strip()
        bad = status.isin(STATUS_DROP_CODES) | status.str.lower().str.contains(STATUS_DROP_TEXT, regex=True)
        steps.append(("survey preview, test or spam (Status)", ~bad))
    if flt.get("finished_only") and "Finished" in df.columns:
        steps.append(("not finished (Finished)", df["Finished"].astype(str).str.strip().str.lower().isin(["true", "1"])))
    if flt.get("full_progress_only") and "Progress" in df.columns:
        steps.append(("progress below 100% (Progress)", pd.to_numeric(df["Progress"], errors="coerce").eq(100)))
    if flt.get("require_ip") and "HasIPAddress" in df.columns:
        steps.append(("no IP address recorded", df["HasIPAddress"].astype(bool)))
    if flt.get("channel") and "DistributionChannel" in df.columns:
        steps.append((f"distribution channel not \"{flt['channel']}\"",
                      df["DistributionChannel"].astype(str).str.strip().str.lower().eq(str(flt["channel"]).lower())))
    return steps


def filter_responses(df, label, flt, report=None):
    """
    Applies the cleaning rules in order and returns the kept rows. Prints how many rows each rule
    removed (counted after the earlier rules) and how many fail it in total (rules overlap).
    If report is a dict, the same counts are stored in it (only counts, never rows).
    """
    keep = pd.Series(True, index=df.index)
    rows = []
    for text, ok in cleaning_steps(df, flt):
        removed = int((keep & ~ok).sum())
        rows.append({"rule": text, "removed": removed, "fail_in_total": int((~ok).sum())})
        keep &= ok
    print(f"  {label}: {int(keep.sum())} of {len(df)} rows kept")
    for r in rows:
        print(f"    - {r['removed']:>4} removed: {r['rule']}  ({r['fail_in_total']} rows fail this rule in total)")
    if report is not None:
        report.update({"rows_in_file": len(df), "kept": int(keep.sum()), "steps": rows})
    return df[keep]


def eligible_residents(df, rules):
    """Drops residents who failed a screening question (under 18, or answering for someone they don't know well)."""
    keep = pd.Series(True, index=df.index)
    if rules.get("adults_only") and "E1" in df.columns:
        keep &= df["E1"].astype(str).str.strip() != "No"
    if rules.get("drop_unknown_proxy") and "E2b" in df.columns:
        keep &= df["E2b"].astype(str).str.strip() != "No"
    print(f"  resident: {int(keep.sum())} of {len(df)} rows pass the screening questions")
    return df[keep]


def clean_responses(resident_df, service_provider_df, flt=None, eligibility=None):
    """
    The responses that are counted everywhere on the site, and a report of what was removed.
    Returns ({"resident": df, "service_provider": df}, {"resident": {...counts}, "service_provider": {...}}).
    """
    flt = FILTER if flt is None else flt
    eligibility = ELIGIBILITY if eligibility is None else eligibility
    report = {"resident": {}, "service_provider": {}}
    resident = filter_responses(resident_df, "resident", flt, report["resident"])
    before = len(resident)
    resident = eligible_residents(resident, eligibility)
    report["resident"]["screening_removed"] = before - len(resident)
    report["resident"]["analyzed"] = len(resident)
    provider = filter_responses(service_provider_df, "service provider", flt, report["service_provider"])
    report["service_provider"]["analyzed"] = len(provider)
    return {"resident": resident, "service_provider": provider}, report
