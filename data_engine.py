"""Layer 1: deterministic stats computation. No LLM involved.

Reads the ICSR Excel export and produces a single dict of pre-computed
numbers that every downstream section pulls from. If a number appears in
the final report, it was computed here.
"""
import pandas as pd
import config

REACTION_COL = "patient_reaction_reactionmeddrapt"
OUTCOME_COL = "patient_reaction_reactionoutcome"
AGE_GROUPS = [(0, 17, "0-17"), (18, 44, "18-44"), (45, 64, "45-64"), (65, 999, "65+")]


def read_table(path: str) -> pd.DataFrame:
    """Load the ICSR line listing. Accepts .csv or .xlsx — the dataset ships as
    CSV, this repo was developed against an .xlsx export of the same rows."""
    return pd.read_csv(path) if path.lower().endswith(".csv") else pd.read_excel(path)


def load_cases(path: str) -> pd.DataFrame:
    """One row per case (safetyreportid), keeping the latest report version.

    The source file has multiple rows per case for follow-up amendments
    (same safetyreportid, higher safetyreportversion, updated admin fields).
    Latest version is authoritative for case-level facts (seriousness, demographics).
    """
    df = read_table(path)
    df = df.sort_values("safetyreportversion")
    return df.drop_duplicates("safetyreportid", keep="last")


def _split(series: pd.Series) -> list[str]:
    """Explode a comma-joined per-reaction field into individual values."""
    out = []
    for val in series.dropna():
        out.extend(v.strip() for v in str(val).split(","))
    return out


def _age_bucket(age_years: float) -> str:
    for lo, hi, label in AGE_GROUPS:
        if lo <= age_years <= hi:
            return label
    return "unknown"


def _reaction_counts(cases: pd.DataFrame) -> pd.Series:
    """Individual reaction-record counts from a cases dataframe."""
    reactions = _split(cases[REACTION_COL])
    return pd.Series(reactions).value_counts()


def compute_stats(path: str) -> dict:
    cases = load_cases(path)
    n = len(cases)

    yes = lambda col: int((cases[col] == "yes").sum())  # noqa: E731

    # Age: only 'year'-unit rows with non-null age are usable as plain integers.
    # 8 cases have unit=year but null age — excluded here (documented in validation layer).
    age_years = cases.loc[
        (cases.patient_patientonsetageunit == "year") &
        (cases.patient_patientonsetage.notna()),
        "patient_patientonsetage",
    ]

    # Reaction counts — all cases (reaction-level records, not case counts)
    reaction_counts = _reaction_counts(cases)

    # Reaction counts — serious cases only
    serious_cases = cases[cases["serious"] == "serious"]
    serious_reaction_counts = _reaction_counts(serious_cases)

    outcomes = _split(cases[OUTCOME_COL])
    outcome_counts = pd.Series(outcomes).value_counts()

    monthly = pd.to_datetime(cases.receivedate, format="%Y%m%d").dt.to_period("M")
    monthly_trend = monthly.value_counts().sort_index()

    # Country: using config.COUNTRY_COL = "occurcountry"
    country_dist = cases[config.COUNTRY_COL].value_counts()

    return {
        "total_cases": n,
        "reporting_period": {
            "start": str(pd.to_datetime(cases.receivedate, format="%Y%m%d").min().date()),
            "end": str(pd.to_datetime(cases.receivedate, format="%Y%m%d").max().date()),
        },
        "case_counts": {
            "serious": int((cases.serious == "serious").sum()),
            "non_serious": int((cases.serious == "not serious").sum()),
        },
        "seriousness_breakdown": {
            "death": yes("seriousnessdeath"),
            "life_threatening": yes("seriousnesslifethreatening"),
            "hospitalization": yes("seriousnesshospitalization"),
            "disabling": yes("seriousnessdisabling"),
            "congenital_anomaly": yes("seriousnesscongenitalanomali"),
            "other": yes("seriousnessother"),
        },
        "expedite_criteria": {
            "alert_cases": yes("fulfillexpeditecriteria"),
            "non_alert": int((cases.fulfillexpeditecriteria == "no").sum()),
        },
        "demographics": {
            "sex": cases.patient_patientsex.value_counts(dropna=False)
                .rename(index={float("nan"): "unknown"}).to_dict(),
            # Age groups computed on non-null year-unit ages only (dropna applied)
            "age_groups": pd.Series([_age_bucket(a) for a in age_years]).value_counts().to_dict(),
            "age_null_in_year_unit": int(
                (cases.patient_patientonsetageunit == "year").sum() - len(age_years)
            ),
            "age_stats": {
                "mean": round(age_years.mean(), 1),
                "median": round(age_years.median(), 1),
                "min": int(age_years.min()),
                "max": int(age_years.max()),
                "n_reported": int(age_years.count()),
            },
        },
        "country_distribution": country_dist.to_dict(),
        "country_col_used": config.COUNTRY_COL,
        # Top N reactions — all cases (reaction-level record counts)
        "top_reactions": reaction_counts.head(config.TOP_N_REACTIONS).to_dict(),
        # All reaction names (for validator)
        "all_reaction_names": sorted(set(_split(cases[REACTION_COL]))),
        # Top N reactions — serious cases only (reaction-level record counts)
        "top_serious_reactions": serious_reaction_counts.head(config.TOP_N_REACTIONS).to_dict(),
        # Note: Drug ineffective differs between all-cases (61) and serious-only (60)
        # because one non-serious case reported it.
        "drug_ineffective_all_cases": int(reaction_counts.get("Drug ineffective", 0)),
        "drug_ineffective_serious_only": int(serious_reaction_counts.get("Drug ineffective", 0)),
        "outcomes": outcome_counts.to_dict(),
        "total_outcome_records": int(outcome_counts.sum()),
        "reporter_types": cases.primarysource_qualification.value_counts(dropna=False).to_dict(),
        "report_types": cases.reporttype.value_counts().to_dict(),
        "monthly_trend": {str(k): int(v) for k, v in monthly_trend.items()},
        "case_listing": cases[[
            "safetyreportid", config.COUNTRY_COL, "serious", "seriousnessdeath",
            "patient_patientsex", "patient_patientonsetage", REACTION_COL, OUTCOME_COL,
        ]].to_dict("records"),
    }


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else config.DATA_PATH
    stats = compute_stats(path)

    # Assertions
    assert stats["total_cases"] == 1150, stats["total_cases"]
    assert stats["case_counts"]["serious"] + stats["case_counts"]["non_serious"] == 1150
    assert stats["seriousness_breakdown"]["death"] == 75
    assert sum(stats["demographics"]["sex"].values()) == 1150
    assert sum(stats["demographics"]["age_groups"].values()) == stats["demographics"]["age_stats"]["n_reported"] == 1055
    assert len(stats["case_listing"]) == 1150
    assert stats["top_reactions"]["Drug interaction"] == 47
    assert stats["top_serious_reactions"]["Drug ineffective"] == 60
    assert stats["drug_ineffective_all_cases"] == 61
    assert "Acute kidney injury" in stats["all_reaction_names"]
    print("OK —", stats["total_cases"], "cases,", stats["case_counts"]["serious"], "serious")
    print("Top reactions (all):", list(stats["top_reactions"].items())[:5])
    print("Top reactions (serious):", list(stats["top_serious_reactions"].items())[:5])
