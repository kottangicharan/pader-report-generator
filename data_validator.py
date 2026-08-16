"""Layer 0: pre-analysis data validation. No LLM involved.

Runs before compute_stats(). Checks structural integrity of the raw
Excel export and returns a dict of findings. Warnings are non-fatal;
errors should halt the pipeline.
"""
import pandas as pd

import data_engine

REQUIRED_COLUMNS = [
    "safetyreportid",
    "safetyreportversion",
    "receivedate",
    "serious",
    "seriousnessdeath",
    "seriousnesslifethreatening",
    "seriousnesshospitalization",
    "seriousnessdisabling",
    "seriousnesscongenitalanomali",
    "seriousnessother",
    "fulfillexpeditecriteria",
    "patient_patientsex",
    "patient_patientonsetage",
    "patient_patientonsetageunit",
    "patient_reaction_reactionmeddrapt",
    "patient_reaction_reactionoutcome",
    "primarysource_qualification",
    "reporttype",
    "occurcountry",
]


def validate(path: str) -> dict:
    """Load raw file, run all checks, return a structured report dict."""
    df = data_engine.read_table(path)
    warnings = []
    errors = []

    # --- Column presence ---
    present = [c for c in REQUIRED_COLUMNS if c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        errors.append(f"Missing required columns: {missing}")

    # --- Row / case counts ---
    input_rows = len(df)
    unique_cases = df["safetyreportid"].nunique() if "safetyreportid" in df.columns else None
    duplicate_rows_dropped = input_rows - unique_cases if unique_cases else None

    # --- Deduplication (latest version per case) — same rule data_engine uses ---
    if "safetyreportversion" in df.columns and "safetyreportid" in df.columns:
        cases = data_engine.load_cases(path)
    else:
        cases = df
        warnings.append("Cannot deduplicate: safetyreportid or safetyreportversion missing")

    n_cases = len(cases)

    # --- Missing value summary ---
    key_cols = [c for c in REQUIRED_COLUMNS if c in cases.columns]
    missing_values = {c: int(cases[c].isna().sum()) for c in key_cols}
    for col, count in missing_values.items():
        if count > 0:
            warnings.append(f"{col}: {count} missing value(s) across {n_cases} cases")

    # --- Date parsing ---
    date_errors = 0
    if "receivedate" in cases.columns:
        try:
            parsed = pd.to_datetime(cases["receivedate"], format="%Y%m%d", errors="coerce")
            date_errors = int(parsed.isna().sum())
            if date_errors:
                warnings.append(f"receivedate: {date_errors} value(s) could not be parsed as YYYYMMDD")
        except Exception as e:
            warnings.append(f"receivedate parse error: {e}")

    # --- Age unit distribution ---
    age_unit_dist = {}
    age_null_in_year_unit = 0
    if "patient_patientonsetageunit" in cases.columns:
        age_unit_dist = cases["patient_patientonsetageunit"].value_counts(dropna=False).to_dict()
        age_unit_dist = {str(k): int(v) for k, v in age_unit_dist.items()}
        if "year" in age_unit_dist:
            year_rows = cases[cases["patient_patientonsetageunit"] == "year"]
            age_null_in_year_unit = int(year_rows["patient_patientonsetage"].isna().sum())
            if age_null_in_year_unit:
                warnings.append(
                    f"{age_null_in_year_unit} case(s) have age unit='year' but null age value — "
                    "excluded from age statistics"
                )

    # --- Seriousness values ---
    if "serious" in cases.columns:
        serious_vals = cases["serious"].value_counts(dropna=False).to_dict()
        serious_vals = {str(k): int(v) for k, v in serious_vals.items()}
        unexpected = {k: v for k, v in serious_vals.items() if k not in ("serious", "not serious", "nan")}
        if unexpected:
            warnings.append(f"Unexpected values in 'serious' column: {unexpected}")
    else:
        serious_vals = {}

    # --- Binary flag columns (should be yes/no only) ---
    flag_cols = [
        "seriousnessdeath", "seriousnesslifethreatening", "seriousnesshospitalization",
        "seriousnessdisabling", "seriousnesscongenitalanomali", "seriousnessother",
        "fulfillexpeditecriteria",
    ]
    flag_value_summary = {}
    for col in flag_cols:
        if col in cases.columns:
            vals = cases[col].value_counts(dropna=False).to_dict()
            vals = {str(k): int(v) for k, v in vals.items()}
            flag_value_summary[col] = vals
            unexpected = {k: v for k, v in vals.items() if k not in ("yes", "no", "nan")}
            if unexpected:
                warnings.append(f"{col}: unexpected values {unexpected}")

    result = {
        "status": "ERROR" if errors else ("WARNING" if warnings else "OK"),
        "input_rows": input_rows,
        "unique_cases": unique_cases,
        "duplicate_rows_dropped": duplicate_rows_dropped,
        "cases_after_dedup": n_cases,
        "required_columns_present": present,
        "required_columns_missing": missing,
        "missing_values_by_column": missing_values,
        "date_parse_errors": date_errors,
        "age_unit_distribution": age_unit_dist,
        "age_null_in_year_unit": age_null_in_year_unit,
        "serious_value_distribution": serious_vals,
        "flag_value_summary": flag_value_summary,
        "warnings": warnings,
        "errors": errors,
    }
    return result


def print_report(v: dict) -> None:
    """Pretty-print the validation report to stdout."""
    print(f"\n{'=' * 60}")
    print(f"DATA VALIDATION  [{v['status']}]")
    print(f"{'=' * 60}")
    print(f"  Input rows       : {v['input_rows']}")
    print(f"  Unique cases     : {v['unique_cases']}")
    print(f"  Duplicates dropped: {v['duplicate_rows_dropped']}")
    print(f"  Missing columns  : {v['required_columns_missing'] or 'none'}")
    print(f"  Date parse errors: {v['date_parse_errors']}")
    print(f"  Age unit=year/null: {v['age_null_in_year_unit']} case(s)")
    if v["warnings"]:
        print(f"\n  Warnings ({len(v['warnings'])}):")
        for w in v["warnings"]:
            print(f"    [W] {w}")
    if v["errors"]:
        print(f"\n  Errors ({len(v['errors'])}):")
        for e in v["errors"]:
            print(f"    [E] {e}")
    print(f"{'=' * 60}\n")


if __name__ == "__main__":
    import config
    v = validate(config.DATA_PATH)
    print_report(v)
    assert v["status"] != "ERROR", "Validation failed — fix errors before proceeding"
    print("Validation passed.")
