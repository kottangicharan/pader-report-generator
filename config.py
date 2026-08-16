"""Report metadata and the PADER section registry.

Each entry drives report_generator.py: deterministic sections render straight
from data_engine output (no LLM); narrative sections go through llm_client +
validator. Add a new report type by adding a new SECTIONS list, not by
touching the pipeline.
"""

import glob
import os

DRUG_NAME = "ExampleDrug"

# The dataset is private and is not shipped with this repo. Drop it
# next to the code, one directory up, or point PADER_DATA_PATH at it.
_found = glob.glob("icsr_sample_*.*") or glob.glob("../icsr_sample_*.*")
DATA_PATH = os.environ.get("PADER_DATA_PATH") or (
    _found[0] if _found else "icsr_sample_data.csv"
)

MODEL = "gemini-3.1-flash-lite"

# Country column choice: "occurcountry" is the country where the event occurred.
# "primarysource_reportercountry" is the reporter's country — a different concept.
# We use occurcountry for geographic distribution of adverse events, per PADER convention.
COUNTRY_COL = "occurcountry"

TOP_N_REACTIONS = 10  # How many top reactions to surface in analysis sections

# Known-good figures for THIS dataset, asserted before generation so a silently
# changed input file fails loudly instead of producing a wrong-but-plausible
# report. Swap or empty this dict when pointing the pipeline at other data —
# the structural invariants in main.py are dataset-independent and always run.
EXPECTED = {
    "total_cases": 1150,
    "serious_cases": 1148,
    "death_cases": 75,
    "drug_interaction_reactions": 47,
}

SECTIONS = [
    {"id": "introduction", "title": "Introduction", "deterministic": False},
    {"id": "data_limitations", "title": "Data Limitations and Scope", "deterministic": True},
    {"id": "summary_tabulation", "title": "Summary Tabulation of Serious Adverse Events", "deterministic": False},
    {"id": "narrative_summary", "title": "Narrative Summary and Analysis", "deterministic": False},
    {"id": "demographics", "title": "Patient Demographics", "deterministic": False},
    {"id": "reaction_analysis", "title": "Reaction Analysis", "deterministic": False},
    {"id": "serious_cases", "title": "Serious Cases and 15-Day Alert Reports", "deterministic": False},
    {"id": "trends", "title": "Trends", "deterministic": False},
    {"id": "history_of_actions", "title": "History of Actions Taken", "deterministic": True},
    {"id": "case_listing", "title": "Case Listing", "deterministic": True},
]
