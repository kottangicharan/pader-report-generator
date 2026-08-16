"""Layer 1 verification: does the generated text's numbers and reaction names
actually exist in the source stats? Deterministic, no second LLM call."""
import re

# ponytail: reaction-name check is a keyword heuristic, not real NER — it flags
# medical-sounding phrases (by common adverse-event suffix words) that aren't in
# the dataset's own vocabulary. Ceiling: misses fabricated terms with no matching
# keyword. Upgrade to a MedDRA term list / LLM reviewer if false negatives show up.
_REACTION_SUFFIX_WORDS = {
    "injury", "failure", "disorder", "syndrome", "reaction", "haemorrhage", "hemorrhage",
    "arrest", "shock", "attack", "pain", "itis", "osis", "emia", "algia", "pathy",
    "anaemia", "anemia", "spasm", "spasms", "dysfunction", "insufficiency", "infection",
    "fibrillation", "embolism", "thrombosis", "oedema", "edema", "rash", "fever",
    "nausea", "vomiting", "dizziness", "fatigue", "weakness", "bradycardia",
    "tachycardia", "hypotension", "hypertension", "bronchospasm",
}


def _expected_numbers(stats_slice: dict) -> set[str]:
    found = set()

    def walk(v):
        if isinstance(v, (int, float)):
            found.add(str(v))
            found.add(f"{v:,}")
        elif isinstance(v, str):
            # Extract all digit sequences from strings (e.g. years from date ranges like "2020-03-16")
            for m in re.findall(r"\d+", v):
                found.add(m)
        elif isinstance(v, dict):
            # Keys as well as values: _fmt_counts renders both into the prompt
            # ("- 2025-01: 75"), so figures carried in keys — month labels, age
            # bands — are legitimately quotable by the model.
            for k, x in v.items():
                walk(k)
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(stats_slice)
    return found


def validate_section(generated_text: str, context: dict, all_reaction_names: list[str]) -> dict:
    issues = []

    expected = _expected_numbers(context)
    for match in re.findall(r"\b\d[\d,]*(?:\.\d+)?\b", generated_text):
        clean = match.replace(",", "")
        if match in expected or clean in expected:
            continue
        # tolerate small integers (paragraph counts, list positions, ordinals, "15-day" etc.)
        if clean.isdigit() and int(clean) < 50:
            continue
        issues.append(f"number '{match}' not found in source data for this section")

    valid = {r.lower() for r in all_reaction_names}
    # Cap at 3 words: MedDRA preferred terms are short ("Acute kidney injury"),
    # while the false positives are sentence fragments that happen to end on a
    # suffix word ("These figures represent reaction").
    for phrase in re.findall(r"\b[A-Z][a-z]+(?:\s[a-z]+){0,2}\b", generated_text):
        last_word = phrase.rsplit(" ", 1)[-1].lower()
        looks_medical = any(last_word.endswith(suf) for suf in _REACTION_SUFFIX_WORDS)
        if looks_medical and phrase.lower() not in valid:
            issues.append(f"possible fabricated reaction term: '{phrase}'")

    return {"passed": len(issues) == 0, "issues": issues}


if __name__ == "__main__":
    ctx = {"total_cases": 1150, "serious": 1148, "top_reactions": {"Acute kidney injury": 88}}
    valid_reactions = ["Acute kidney injury"]

    ok = validate_section(
        "There were 1150 total cases, of which 1148 were serious, most commonly Acute kidney injury.",
        ctx, valid_reactions,
    )
    assert ok["passed"], ok

    bad_number = validate_section("There were 9999 total cases.", ctx, valid_reactions)
    assert not bad_number["passed"], bad_number

    bad_reaction = validate_section("Patients also experienced Bronchospasm.", ctx, valid_reactions)
    assert not bad_reaction["passed"], bad_reaction

    # Regression: figures living in dict keys (month labels) must be accepted —
    # they are rendered into the prompt, so the model is entitled to quote them.
    trend_ctx = {"monthly_trend": {"2024-12": 21, "2025-07": 109}}
    trend = validate_section(
        "Volume rose from 21 in 2024-12 to a peak of 109 in 2025-07.", trend_ctx, valid_reactions,
    )
    assert trend["passed"], trend

    print("OK —", ok, bad_number, bad_reaction, trend)
