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


def _read(path):
    if not path.exists():
        raise FileNotFoundError(f"Response file not found: {path}")
    df = pd.read_csv(path, header=0, skiprows=[1, 2], low_memory=False)
    return df.drop(columns=IDENTIFYING_COLUMNS, errors="ignore")


def load_responses():
    """Returns (resident_response, service_provider_response) as pandas DataFrames."""
    resident_response = _read(RESIDENT_CSV)
    service_provider_response = _read(SERVICE_PROVIDER_CSV)
    print(f"Loaded {len(resident_response)} resident rows and "
          f"{len(service_provider_response)} service provider rows")
    return resident_response, service_provider_response