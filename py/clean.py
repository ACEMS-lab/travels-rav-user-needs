"""
clean.py  -  which survey responses are counted. Used by BOTH outputs, so the main page (animation and
bar chart, py/generate_animation.py) and the survey results page (py/analyze_survey.py) always count
exactly the same people.

    clean_responses(resident_df, service_provider_df)  ->  {"resident": df, "service_provider": df}, report

Steps, in order (each can be switched off in FILTER / ELIGIBILITY below):
  1. survey previews, tests and spam (Status)
  2. unfinished responses (Finished), progress below 100% (Progress)
  3. no IP address recorded, distribution channel not "anonymous"
  4. both groups: responses on the audit's exclusion list (content/response/exclusions.csv)
  5. residents only, following the project's response audit:
       not a pilot response, adult eligibility confirmed (E1 = Yes), ZIP in the rural eligibility list (E3),
       no proxy-knowledge failure (E2b), no community-screen failure (E4),
       at least one answer from Q10_1 to Q23 (people screened out by the survey stop before Q10)
  6. residents only: the audit's quality rules (weak open answers with a very short duration or identical
     answers across the rating grids). The open answers are read only to decide "weak or not".
     Other suspicious responses are listed in content/response/review_flags.csv for a person to decide.
  7. residents only: when Dr. Li's reviewed list (AUDIT_FILES["approved"]) exists, exactly the responses on
     it are counted instead; steps 4-6 are then a cross-check, and how far they agree goes in the report.
The report holds only counts (how many rows each step removed), never rows.
"""
import re
from pathlib import Path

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
# is combined into "Other" or shown as "<5", never as an exact number.
# 1 = no threshold: every count is shown exactly (chosen 2026-11-22). Set back to 5 to hide small groups again.
MIN_CELL = 1

# Private files from the project's response audit, kept in content/response/ (never committed).
# A missing file is reported and its rule skipped, so the pipeline still runs without it.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
AUDIT_FILES = {
    # one row per excluded response: columns ResponseId, reason (e.g. zip, quality, pilot, pending)
    "exclusions": "content/response/exclusions.csv",
    # the rural ZIP eligibility list, the first file found:
    #  - the audit's frozen list (a column named zip, or the first column), if Dr. Li shares it
    #  - the USDA ERS 2020 ZIP RUCA codes, as used in Dr. Li's analysis, downloaded unchanged from
    #    https://www.ers.usda.gov/data-products/rural-urban-commuting-area-codes (ZIP code CSV);
    #    a ZIP is eligible when its PrimaryRUCA is in RURAL_RUCA (micropolitan, small town, rural)
    #  - the HRSA FORHP list as downloaded (forhp-eligible-zips.xlsx)
    "rural_zips": ["content/response/rural_zips.csv", "content/response/ruca-2020-zip.csv",
                   "content/response/forhp-eligible-zips.xlsx"],
    # written on every run: residents with quality flags, for review (ResponseId and the numbers only)
    "review_flags": "content/response/review_flags.csv",
    # state of each ZIP code: the "State" column of the same USDA ERS 2020 ZIP RUCA file
    "zip_states": "content/response/ruca-2020-zip.csv",
    # Dr. Li's final, reviewed list of approved residents (sheet "Validated responses": aid, source_record)
    "approved": "content/response/TRAVELS_Resident_Clean_1014.xlsx",
}

# Residents: when the approved list exists, exactly the responses on it are counted (the review is complete,
# 2026-12-19). The rules below still run, as a cross-check reported in appendix.md.
# False = count the residents the rules keep, as before.
USE_APPROVED_LIST = True
APPROVED_SHEET = "Validated responses"

# Where a resident is counted on the state maps: the state of the ZIP code they reported (E3), looked up
# in the USDA ERS 2020 ZIP RUCA file, as in Dr. Li's analysis ("state assigned from the reported ZIP").
# Service providers are not asked for a ZIP, so they keep the approximate location from their internet
# connection. False = place everyone by internet location, as before.
STATE_FROM_ZIP = True
ZIP_COLUMN = "E3"
STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
    "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "PR": "Puerto Rico",
}

# Resident eligibility, in the order applied. Each removed count is reported in appendix.md.
ELIGIBILITY = {
    "adults_only": True,          # E1 must be "Yes" (a blank is unresolved, so it is not counted)
    "rural_zip_only": True,       # E3 must be in the rural ZIP list (AUDIT_FILES["rural_zips"])
    "drop_unknown_proxy": True,   # E2b "No": does not know the other person's travel well enough
    "community_screen": True,     # E4 suburban / urban: outside the rural and small-town audience
    "substantive_only": True,     # at least one nonblank answer from Q10_1 to Q23
    "drop_pilot": True,           # responses started before PILOT_BEFORE (the pilot test); applied last
}
# Pilot: the audit removed 2 pilot responses. The two earliest finished responses (Oct 20, and Oct 26
# 14:47) come before the soft launch (a cluster from Oct 26 14:57). Inferred from the dates; confirm with Dr. Li.
PILOT_BEFORE = "2026-10-26 14:50"
# Primary RUCA codes counted as rural: 4-6 micropolitan, 7-9 small town, 10 rural. 1-3 are metropolitan,
# 99 is not coded (water, no population). Dr. Li's approved sample has only codes 4-10.
RURAL_RUCA = range(4, 11)
COMMUNITY_FAIL = {"Suburban area", "Urban or city area"}
SUBSTANTIVE_RANGE = ("Q10_1", "Q23")

# Response quality (residents), from the project's response audit. Applied after eligibility.
# The three open questions are read only to decide "weak or not"; no text is stored or printed.
QUALITY = {
    "drop_low_quality": True,
    "texts": ["Q21", "Q22", "Q23"],                  # concern / most useful trip / what researchers should know
    "grids": ["Q10", "Q11", "Q12", "Q18", "Q20"],    # rating grids checked for identical answers
    "short_seconds": round(484 / 3, 1),              # one third of 484 s
    "max_seconds": 242,                              # half of 484 s
    "min_uniform_grids": 3,
}
# A weak open answer: blank, fewer than 3 letters, no vowels or only 1-2 different letters (keyboard mashing),
# or one of these non-answers (compared in lower case without punctuation)
NONRESPONSIVE = {
    "na", "n a", "none", "no", "nothing", "idk", "i dont know", "dont know", "i do not know", "do not know",
    "not sure", "unsure", "no idea", "no comment", "nope", "nah", "yes", "ok", "okay", "good", "fine",
    "nothing really", "no concerns", "no concern", "none really", "not applicable", "nil", "null", "same",
    "same as above", "no opinion", "unknown", "nothing comes to mind", "no answer", "pass", "nothing at all",
    "none at all",
}

# Qualtrics "Status" codes that are not real responses. Exports can hold the number or the text:
# 1 Survey Preview, 2 Survey Test, 8 Spam, 9 Preview Spam, 12 Imported Spam, 16 Offline (spam check), 17 Offline preview
STATUS_DROP_CODES = {"1", "2", "8", "9", "12", "16", "17"}
STATUS_DROP_TEXT = "preview|test|spam"

# Screening questions, as reported in the appendix
SCREENING_QUESTIONS = {
    "E1": "Are you 18 years of age or older?",
    "E2": "Whose transportation experiences will you answer about?",
    "E2a": "(answered both) Which will you answer about?",
    "E2b": "(answering about someone else) Do you know their travel well enough to answer?",
    "E4": "Which best describes the community where you live?",
}
LOST_APOSTROPHE = "�"     # the export's curly apostrophe arrives as the replacement character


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


def _apply_steps(df, steps):
    """Applies (description, keep-mask) steps in order. Returns the keep mask and one count row per step."""
    keep = pd.Series(True, index=df.index)
    rows = []
    for text, ok in steps:
        rows.append({"rule": text, "removed": int((keep & ~ok).sum()), "fail_in_total": int((~ok).sum())})
        keep &= ok
    return keep, rows


def _print_steps(rows):
    for r in rows:
        print(f"    - {r['removed']:>4} removed: {r['rule']}  ({r['fail_in_total']} rows fail this rule in total)")


def filter_responses(df, label, flt, report=None):
    """
    Applies the cleaning rules in order and returns the kept rows. Prints how many rows each rule
    removed (counted after the earlier rules) and how many fail it in total (rules overlap).
    If report is a dict, the same counts are stored in it (only counts, never rows).
    """
    keep, rows = _apply_steps(df, cleaning_steps(df, flt))
    print(f"  {label}: {int(keep.sum())} of {len(df)} rows kept")
    _print_steps(rows)
    if report is not None:
        report.update({"rows_in_file": len(df), "kept": int(keep.sum()), "steps": rows})
    return df[keep]


# ---- audit files ----

def _text(df, col):
    """A column as stripped text with blanks as NA; a missing column is all NA."""
    if col not in df.columns:
        return pd.Series(pd.NA, index=df.index, dtype="string")
    return df[col].astype("string").str.strip().replace("", pd.NA)


def zip5(series):
    """ZIP codes as 5-digit text ("12010.0" -> "12010", "2881" -> "02881"); anything else becomes NA."""
    z = series.astype("string").str.strip().str.replace(r"\.0+$", "", regex=True)
    return z.where(z.str.fullmatch(r"\d{3,5}").fillna(False)).str.zfill(5)


def _read_audit_file(key, root=None):
    """The first existing file listed under AUDIT_FILES[key] (.csv or .xlsx) as text, or None."""
    names = AUDIT_FILES[key] if isinstance(AUDIT_FILES[key], list) else [AUDIT_FILES[key]]
    for name in names:
        path = (PROJECT_ROOT if root is None else Path(root)) / name
        if path.exists():
            return (pd.read_excel(path, dtype=str) if path.suffix.lower() in (".xlsx", ".xls")
                    else pd.read_csv(path, dtype=str, encoding_errors="replace"))
    print(f"  note: {' or '.join(names)} not found, so that rule is skipped")
    return None


def load_exclusions(root=None):
    """{ResponseId: reason} from the audit's exclusion list, or None when the file is missing."""
    t = _read_audit_file("exclusions", root)
    if t is None:
        return None
    ids = t["ResponseId"].astype(str).str.strip()
    reasons = (t["reason"].astype("string").str.strip().str.lower().fillna("audit") if "reason" in t.columns
               else pd.Series("audit", index=t.index))
    return dict(zip(ids, reasons))


def load_rural_zips(root=None):
    """The set of eligible 5-digit ZIP codes, or None when the file is missing."""
    t = _read_audit_file("rural_zips", root)
    if t is None:
        return None
    col = next((c for c in t.columns if "zip" in str(c).lower() or str(c).strip().lower() == "zcta"), t.columns[0])
    ruca = next((c for c in t.columns if str(c).strip().lower() == "primaryruca"), None)
    if ruca is not None:                      # the USDA RUCA file lists every ZIP: keep the rural codes
        code = pd.to_numeric(t[ruca], errors="coerce")
        t = t[code.isin(list(RURAL_RUCA))]
    return set(zip5(t[col]).dropna())


_ZIP_STATES = {}


def load_zip_states(root=None):
    """{5-digit ZIP: state name} from the USDA RUCA file, or None when the file is missing (read once)."""
    key = str(root)
    if key not in _ZIP_STATES:
        t = _read_audit_file("zip_states", root)
        if t is None:
            _ZIP_STATES[key] = None
        else:
            col = next(c for c in t.columns if "zip" in str(c).lower())
            names = t["State"].astype("string").str.strip().str.upper().map(STATE_NAMES)
            _ZIP_STATES[key] = dict(zip(zip5(t[col]), names))
    return _ZIP_STATES[key]


def states_from_zip(df, lookup):
    """State name of each row's reported ZIP (ZIP_COLUMN); NA when blank or not in the lookup."""
    return zip5(df[ZIP_COLUMN]).map(lookup).astype("string")


def load_approved(root=None):
    """Dr. Li's approved residents as a DataFrame with aid and source_record, or None when missing."""
    path = (PROJECT_ROOT if root is None else Path(root)) / AUDIT_FILES["approved"]
    if not path.exists():
        print(f"  note: {AUDIT_FILES['approved']} not found, so residents are chosen by the rules")
        return None
    t = pd.read_excel(path, sheet_name=APPROVED_SHEET, dtype=str, usecols=["aid", "source_record"])
    return t.assign(aid=t["aid"].astype("string").str.strip())


def apply_approved(raw, approved):
    """
    The raw rows on the approved list. source_record is the row's number among the data rows of the
    export (1 = first response); each row's aid must agree, or the run stops, because a different export
    would silently count the wrong people.
    """
    pos = pd.to_numeric(approved["source_record"], errors="coerce") - 1
    ok = pos.between(0, len(raw) - 1)
    aid = raw["aid"].astype("string").str.strip() if "aid" in raw.columns else None
    if aid is None or not ok.all():
        raise SystemExit("The approved list does not fit this resident export (missing aid column or rows). "
                         "Use the export the list was made from.")
    pos = pos.astype(int)
    mismatch = int((aid.iloc[pos].values != approved["aid"].values).sum())
    if mismatch:
        raise SystemExit(f"The approved list does not match this resident export: {mismatch} rows have a "
                         "different aid. Use the export the list was made from, or ask Dr. Li for an updated list.")
    return raw.iloc[sorted(pos)]


def apply_exclusions(df, exclusions, label):
    """Drops responses on the exclusion list. Returns (kept rows, counts) or (df, None) without a list."""
    if exclusions is None or "ResponseId" not in df.columns:
        return df, None
    reason = df["ResponseId"].astype(str).str.strip().map(exclusions)
    hit = reason.notna()
    counts = {"removed": int(hit.sum()), "by_reason": {str(k): int(v) for k, v in reason[hit].value_counts().items()}}
    print(f"  {label}: {counts['removed']} removed by the audit exclusion list")
    return df[~hit], counts


# ---- resident eligibility ----

def screening_steps(df, rules, rural_zips=None):
    """Resident eligibility rules as (description, keep-mask) pairs, in the order applied."""
    steps = []
    if rules.get("adults_only") and "E1" in df.columns:
        steps.append(("adult eligibility not confirmed (E1 is not Yes)", _text(df, "E1").eq("Yes").fillna(False)))
    if rules.get("rural_zip_only") and rural_zips is not None and "E3" in df.columns:
        steps.append(("ZIP not in the rural eligibility list (E3)", zip5(df["E3"]).isin(rural_zips).fillna(False)))
    if rules.get("drop_unknown_proxy") and "E2b" in df.columns:
        steps.append(("does not know the other person's travel well enough (E2b = No)",
                      ~_text(df, "E2b").eq("No").fillna(False)))
    if rules.get("community_screen") and "E4" in df.columns:
        steps.append(("suburban or urban community (E4)", ~_text(df, "E4").isin(COMMUNITY_FAIL).fillna(False)))
    first, last = SUBSTANTIVE_RANGE
    if rules.get("substantive_only") and first in df.columns and last in df.columns:
        cols = list(df.columns)
        block = df[cols[cols.index(first):cols.index(last) + 1]].astype("string")
        answered = block.apply(lambda c: c.str.strip().replace("", pd.NA)).notna()
        steps.append((f"no answer from {first} to {last}", answered.any(axis=1)))
    # Last, so its count is the pilot responses that every other rule would have kept
    if rules.get("drop_pilot") and PILOT_BEFORE and "StartDate" in df.columns:
        started = pd.to_datetime(df["StartDate"], errors="coerce")
        steps.append((f"pilot test (started before {PILOT_BEFORE})", ~(started < pd.Timestamp(PILOT_BEFORE)).fillna(False)))
    return steps


def screening_answers(df):
    """How many rows gave each answer to each screening question (counts only). Blank = not asked or skipped."""
    out = {}
    for col in SCREENING_QUESTIONS:
        if col in df.columns:
            answers = _text(df, col).fillna("(blank)").str.replace(LOST_APOSTROPHE, "'", regex=False)
            out[col] = {str(k): int(v) for k, v in answers.value_counts().items()}
    return out


def eligible_residents(df, rules, report=None, rural_zips=None):
    """
    Keeps residents who pass every rule in ELIGIBILITY. If report is a dict, report["screening"] gets the
    rows each rule removed (after the earlier rules) and how many fail it in total. Counts only.
    """
    keep, rows = _apply_steps(df, screening_steps(df, rules, rural_zips))
    print(f"  resident: {int(keep.sum())} of {len(df)} rows pass the eligibility rules")
    _print_steps(rows)
    if report is not None:
        report["screening"] = {"rows_checked": len(df), "steps": rows,
                               "zip_list_applied": bool(rules.get("rural_zip_only") and rural_zips is not None),
                               "answers": screening_answers(df)}
    return df[keep]


# ---- response quality ----

def _norm_text(value):
    """Lower case, curly apostrophes and punctuation removed, spaces collapsed."""
    t = str(value).lower().replace("’", "").replace("'", "").replace(LOST_APOSTROPHE, "")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", t)).strip()


def weak_answer(value):
    """True for a weak open answer: blank, a non-answer, or not a real word (see NONRESPONSIVE)."""
    if value is None or pd.isna(value):
        return True
    n = _norm_text(value)
    letters = re.sub(r"[^a-z]", "", n)
    return (len(letters) < 3 or n in NONRESPONSIVE or not re.search(r"[aeiouy]", letters)
            or len(set(letters)) <= 2)


def quality_measures(df, q=None):
    """Per resident: duration (s), uniform grids, weak open answers (0-3), all three texts identical."""
    q = QUALITY if q is None else q
    if "Duration (in seconds)" in df.columns:
        seconds = pd.to_numeric(df["Duration (in seconds)"], errors="coerce")
    else:
        seconds = pd.Series(float("nan"), index=df.index)
    texts = [t for t in q["texts"] if t in df.columns]
    weak = sum((df[t].map(weak_answer) for t in texts), pd.Series(0, index=df.index)).astype(int)
    norm = df[texts].apply(lambda s: s.map(lambda v: _norm_text(v) if pd.notna(v) else None)) if texts else None
    if texts:
        same = norm.notna().all(axis=1) & norm.nunique(axis=1, dropna=True).eq(1)
    else:
        same = pd.Series(False, index=df.index)
    return {"seconds": seconds, "grids": uniform_grids(df, q["grids"]), "weak": weak, "same": same,
            "n_texts": len(texts), "n_grids": len(q["grids"])}


def quality_steps(df, q=None):
    """The audit's quality rules as (description, keep-mask) pairs, in the order applied."""
    q = QUALITY if q is None else q
    m = quality_measures(df, q)
    if not q.get("drop_low_quality") or m["n_texts"] == 0:
        return []
    all_weak = m["weak"].eq(m["n_texts"])
    s, g = m["seconds"], m["grids"]
    return [
        (f"all open answers weak and under {q['short_seconds']} seconds",
         ~(all_weak & (s < q["short_seconds"])).fillna(False)),
        (f"all open answers weak, under {q['max_seconds']} seconds and {q['min_uniform_grids']}+ identical grids",
         ~(all_weak & (s < q["max_seconds"]) & (g >= q["min_uniform_grids"])).fillna(False)),
        (f"the same weak answer to all open questions and all {m['n_grids']} grids identical",
         ~(all_weak & m["same"] & g.eq(m["n_grids"]))),
    ]


def review_mask(df, q=None):
    """Kept residents worth a human look: fast with identical grids, or the same text in all three answers."""
    q = QUALITY if q is None else q
    m = quality_measures(df, q)
    fast = (m["seconds"] < q["short_seconds"]) | ((m["seconds"] < q["max_seconds"]) & (m["grids"] >= q["min_uniform_grids"]))
    return (fast.fillna(False) | m["same"]), m


def quality_residents(df, report=None, q=None):
    """Drops low-quality responses (QUALITY). Counts only go into report["quality"]."""
    q = QUALITY if q is None else q
    keep, rows = _apply_steps(df, quality_steps(df, q))
    print(f"  resident: {int(keep.sum())} of {len(df)} rows pass the quality rules")
    _print_steps(rows)
    if report is not None:
        report["quality"] = {"rows_checked": len(df), "steps": rows,
                             "settings": {k: v for k, v in q.items() if k != "drop_low_quality"}}
    return df[keep]


def write_review_flags(df, path=None):
    """Writes flagged residents (ResponseId and the measures; no answers) to the private review file."""
    flag, m = review_mask(df)
    path = PROJECT_ROOT / AUDIT_FILES["review_flags"] if path is None else Path(path)
    if "ResponseId" in df.columns and path.parent.exists():
        out = pd.DataFrame({"ResponseId": df["ResponseId"], "duration_seconds": m["seconds"],
                            "identical_grids": m["grids"], "weak_open_answers": m["weak"],
                            "same_text_in_all_three": m["same"]})
        out[flag].to_csv(path, index=False)
    return int(flag.sum())


def uniform_grids(df, grids):
    """How many of the grids each response answered with one identical answer on every item."""
    n = pd.Series(0, index=df.index)
    for g in grids:
        cols = [c for c in df.columns if re.fullmatch(re.escape(g) + r"_\d+", c)]
        if cols:
            v = df[cols].astype("string").apply(lambda c: c.str.strip().replace("", pd.NA))
            n += (v.notna().all(axis=1) & v.nunique(axis=1).eq(1)).astype(int)
    return n


# Questions seen but left unanswered (from the -99 / 0 export codes, counted in py/load_responses.py)
SKIP_BINS = [(0, 0), (1, 2), (3, 5), (6, 10), (11, None)]


def skipped_summary(df):
    """How many counted responses left 0, 1-2, 3-5, ... of the questions they saw unanswered. Counts only."""
    if "SeenUnanswered" not in df.columns or "QuestionsSeen" not in df.columns or df.empty:
        return None
    skipped = df["SeenUnanswered"].astype(int)
    share = skipped / df["QuestionsSeen"].where(df["QuestionsSeen"] > 0)
    bins = {}
    for lo, hi in SKIP_BINS:
        label = str(lo) if lo == hi else (f"{lo}–{hi}" if hi is not None else f"{lo} or more")
        bins[label] = int(skipped.between(lo, hi if hi is not None else float("inf")).sum())
    return {"responses": len(df), "by_number_skipped": bins,
            "median_seen": float(df["QuestionsSeen"].median()),
            "half_or_more_skipped": int((share >= 0.5).sum())}


def clean_responses(resident_df, service_provider_df, flt=None, eligibility=None, write_review=False, root=None):
    """
    The responses that are counted everywhere on the site, and a report of what was removed (counts only).
    Returns ({"resident": df, "service_provider": df}, {"resident": {...counts}, "service_provider": {...}}).
    write_review=True also writes the quality-flag list (content/response/review_flags.csv).
    root: where to look for the audit files (default: the project folder).
    """
    flt = FILTER if flt is None else flt
    eligibility = ELIGIBILITY if eligibility is None else eligibility
    exclusions = load_exclusions(root)
    rural_zips = load_rural_zips(root) if eligibility.get("rural_zip_only") else None
    report = {"resident": {}, "service_provider": {}}

    resident = filter_responses(resident_df, "resident", flt, report["resident"])
    resident, report["resident"]["exclusions"] = apply_exclusions(resident, exclusions, "resident")
    before = len(resident)
    resident = eligible_residents(resident, eligibility, report["resident"], rural_zips)
    report["resident"]["screening_removed"] = before - len(resident)
    before = len(resident)
    resident = quality_residents(resident, report["resident"])
    report["resident"]["quality_removed"] = before - len(resident)
    report["resident"]["analyzed"] = len(resident)
    flagged = write_review_flags(resident) if write_review else int(review_mask(resident)[0].sum())
    report["resident"]["quality"]["flagged_for_review"] = flagged

    approved = load_approved(root) if USE_APPROVED_LIST else None
    if approved is not None:
        final = apply_approved(resident_df, approved)
        by_rules, on_list = set(resident.index), set(final.index)
        report["resident"]["approved_list"] = {
            "file": Path(AUDIT_FILES["approved"]).name, "approved": len(final), "by_rules": len(by_rules),
            "both": len(by_rules & on_list), "rules_only": len(by_rules - on_list),
            "list_only": len(on_list - by_rules)}
        print(f"  resident: counting the {len(final)} on the approved list "
              f"(the rules keep {len(by_rules)}; {len(by_rules & on_list)} on both)")
        resident = final
        report["resident"]["analyzed"] = len(resident)

    provider = filter_responses(service_provider_df, "service provider", flt, report["service_provider"])
    provider, report["service_provider"]["exclusions"] = apply_exclusions(provider, exclusions, "service provider")
    report["service_provider"]["analyzed"] = len(provider)
    report["resident"]["skipped"] = skipped_summary(resident)
    report["service_provider"]["skipped"] = skipped_summary(provider)
    return {"resident": resident, "service_provider": provider}, report
