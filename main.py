"""Pipeline entry point: validate -> analyze -> generate -> review -> assemble."""
import hashlib
import json
from datetime import datetime, timezone

import config
import data_validator
from data_engine import compute_stats
from report_generator import generate_section


def check_invariants(stats: dict) -> None:
    """Halt before any LLM call if the analysis layer disagrees with itself.

    Structural checks hold for any ICSR dataset. Value checks come from
    config.EXPECTED and only apply to the dataset they were recorded for.
    """
    demo = stats["demographics"]
    assert sum(demo["age_groups"].values()) == demo["age_stats"]["n_reported"], \
        "Age group total does not match n_reported"
    assert len(stats["case_listing"]) == stats["total_cases"], \
        f"Case listing has {len(stats['case_listing'])} rows, expected {stats['total_cases']}"
    assert stats["case_counts"]["serious"] + stats["case_counts"]["non_serious"] == stats["total_cases"], \
        "Serious + non-serious does not equal total cases"

    actual = {
        "total_cases": stats["total_cases"],
        "serious_cases": stats["case_counts"]["serious"],
        "death_cases": stats["seriousness_breakdown"]["death"],
        "drug_interaction_reactions": stats["top_reactions"].get("Drug interaction"),
    }
    for key, expected in config.EXPECTED.items():
        assert actual[key] == expected, f"{key}: expected {expected}, got {actual[key]}"


def write_evidence(stats: dict, validation: dict) -> None:
    """The evidence packet every report sentence traces back to, plus the run
    metadata needed to reproduce it. Case listing is excluded — it is already
    rendered in full in the report itself."""
    with open(config.DATA_PATH, "rb") as f:
        data_sha = hashlib.sha256(f.read()).hexdigest()[:16]

    packet = {
        "run": {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "dataset": config.DATA_PATH,
            "dataset_sha256_16": data_sha,
            "model": config.MODEL,
            "drug": config.DRUG_NAME,
            "sections": [s["id"] for s in config.SECTIONS],
        },
        "data_quality": {
            "status": validation["status"],
            "input_rows": validation["input_rows"],
            "unique_cases": validation["unique_cases"],
            "duplicate_rows_dropped": validation["duplicate_rows_dropped"],
            "warnings": validation["warnings"],
        },
        "analysis": {k: v for k, v in stats.items() if k != "case_listing"},
    }
    with open("evidence.json", "w", encoding="utf-8") as f:
        json.dump(packet, f, indent=2, default=str)


if __name__ == "__main__":
    # -- Layer 0: data validation --------------------------------------------
    validation = data_validator.validate(config.DATA_PATH)
    data_validator.print_report(validation)
    if validation["status"] == "ERROR":
        raise SystemExit("Data validation failed - fix errors before proceeding.")

    # -- Layer 1: deterministic stats ----------------------------------------
    print(f"Loading data from {config.DATA_PATH}...")
    stats = compute_stats(config.DATA_PATH)
    print(f"{stats['total_cases']} cases loaded.")

    check_invariants(stats)
    print("Invariant checks passed.")

    write_evidence(stats, validation)
    print("Wrote evidence.json")

    # -- Layers 2+3: context assembly, generation, validation, human review ---
    parts = [f"# Periodic Adverse Drug Experience Report — {config.DRUG_NAME}\n"]
    for section in config.SECTIONS:
        print(f"\nGenerating: {section['title']}...")
        text = generate_section(section, stats)
        if text is not None:
            parts.append(f"## {section['title']}\n\n{text}\n")

    with open("report_output.md", "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    print("\nWrote report_output.md")
