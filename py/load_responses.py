"""
load_responses.py  -  reads the two Qualtrics exports and hands them to the other scripts.

Qualtrics CSV files have 3 header rows:
    row 0: column names            (kept as the header)
    row 1: the full question text  (skipped)
    row 2: internal import IDs     (skipped)
"""
from pathlib import Path

import pandas as pd

# Project root = the folder that holds main.py (one level above this py/ folder)
ROOT = Path(__file__).resolve().parent.parent

RESIDENT_CSV = ROOT / "content" / "response" / "resident.csv"
SERVICE_PROVIDER_CSV = ROOT / "content" / "response" / "service_provider.csv"

# Column names the scripts need. Change them here if Qualtrics renames a column.
config = {
    "lat": "LocationLatitude",
    "lon": "LocationLongitude",
}

# Columns that can identify a person. They are removed right after loading, so they cannot leak
# into a figure, a printout, or a file by accident. Delete a name from this list if you need it.
IDENTIFYING_COLUMNS = [
    "IPAddress", "RecipientLastName", "RecipientFirstName", "RecipientEmail", "ExternalReference",
]


# Yes/no column that replaces the IP address: True if Qualtrics recorded an IP for the response.
# The cleaning step drops rows without one (survey previews have none); the address itself is never kept.
HAS_IP_COLUMN = "HasIPAddress"


# Export settings "Recode seen but unanswered questions as -99" and "... multi-value fields as 0".
# These codes are not answers: they are turned into blanks right after loading, so no chart or rule
# counts them. Before that, each response gets two counts (question columns only, "_TEXT" boxes excluded):
#   QuestionsSeen    - question columns shown to the person (answered, or seen and left unanswered)
#   SeenUnanswered   - of those, how many were left unanswered
SEEN_UNANSWERED = "-99"
SEEN_NONE_SELECTED = "0"     # a code only in multi-select columns (see recode_seen_unanswered)
QUESTIONS_SEEN, SEEN_UNANSWERED_COUNT = "QuestionsSeen", "SeenUnanswered"

# Qualtrics columns that are not questions; codes are never looked for in them (Progress 0 is a real 0%)
METADATA_COLUMNS = {
    "StartDate", "EndDate", "Status", "Progress", "Duration (in seconds)", "Finished", "RecordedDate",
    "ResponseId", "LocationLatitude", "LocationLongitude", "DistributionChannel", "UserLanguage",
    "Last Seen Flow Element ID", "Last Seen Question IDs", "aid", HAS_IP_COLUMN,
}


def recode_seen_unanswered(df):
    """Adds QuestionsSeen / SeenUnanswered and replaces the -99 and multi-select 0 codes with blanks."""
    df = df.copy()
    questions = [c for c in df.columns if c not in METADATA_COLUMNS]
    seen = pd.Series(0, index=df.index)
    unanswered = pd.Series(0, index=df.index)
    for c in questions:
        s = df[c].astype("string").str.strip()
        code = s.eq(SEEN_UNANSWERED).fillna(False)
        # "0" is a code only in multi-select columns, recognised by answers that list several choices
        # ("Medical appointments,Work"). Elsewhere it is a real answer: "0" trips (Q7, Q34), a number, a ZIP.
        if s.str.contains(",", regex=False).fillna(False).any():
            code |= s.eq(SEEN_NONE_SELECTED).fillna(False)
        if not c.endswith("_TEXT"):
            seen += (s.notna() & s.ne("")).astype(int)
            unanswered += code.astype(int)
        if code.any():
            df[c] = df[c].mask(code)
    df[QUESTIONS_SEEN] = seen
    df[SEEN_UNANSWERED_COUNT] = unanswered
    return df


def _read(path):
    if not path.exists():
        raise FileNotFoundError(f"Response file not found: {path}")
    df = pd.read_csv(path, header=0, skiprows=[1, 2], low_memory=False)
    if "IPAddress" in df.columns:
        df[HAS_IP_COLUMN] = df["IPAddress"].fillna("").astype(str).str.strip().ne("")
    df = df.drop(columns=IDENTIFYING_COLUMNS, errors="ignore")
    return recode_seen_unanswered(df)


# A single-choice question in each file whose answers must be text ("Yes", "Public transit agency", ...).
# If they are numbers, the file was exported with "Use numeric values" and every chart would be wrong.
# Checked by py/analyze_survey.py only: the map animation needs just the location, so it still runs.
CHOICE_TEXT_CHECK = {"resident": "E1", "service provider": "Q1"}


def check_choice_text(df, label, column):
    """Stops the run if the answers in `column` are number codes instead of the choice text."""
    if column not in df.columns:
        return
    answers = df[column].dropna().astype(str).str.strip()
    answers = answers[answers != ""]
    if len(answers) and answers.str.fullmatch(r"-?\d+(\.0)?").all():
        raise SystemExit(
            f"\nThe {label} file has number codes instead of answer text (for example column {column} holds "
            f"{', '.join(sorted(answers.unique())[:3])}).\n"
            "Export it again from Qualtrics with 'Use choice text' (not 'Use numeric values'), save it over the old "
            "file, and run python main.py again. The survey results page was not updated.")


def load_responses():
    """Returns (resident_response, service_provider_response) as pandas DataFrames."""
    resident_response = _read(RESIDENT_CSV)
    service_provider_response = _read(SERVICE_PROVIDER_CSV)
    print(f"Loaded {len(resident_response)} resident rows and "
          f"{len(service_provider_response)} service provider rows")
    return resident_response, service_provider_response