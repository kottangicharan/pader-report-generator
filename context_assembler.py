"""Layer 2: turns evidence packet into scoped, section-specific prompts.

Each section gets only the data it needs — smaller prompt, easier to audit,
and it keeps sections independent (regenerate one without touching others).

NOTE: All numbers in prompts come from the evidence packet, never from the
LLM's own memory. The LLM's job is prose generation, not calculation.
"""
import config

SYSTEM_PROMPT = f"""You are a senior regulatory medical writer generating sections of a \
Periodic Adverse Drug Experience Report (PADER) for {config.DRUG_NAME}, in accordance \
with FDA requirements under 21 CFR 314.80.

Rules:
1. Use ONLY the data provided below. Do not infer or fabricate anything not explicitly present.
2. Use a neutral, regulatory tone. No marketing language.
3. Present observations, not conclusions. Say "X was reported" not "X was caused by {config.DRUG_NAME}".
4. Every number you write must exactly match the data provided, character for character.
5. Do not speculate on causality unless the data explicitly supports it.
6. Output plain prose paragraphs only — no headers, no markdown, no bullet lists unless asked.
7. Every figure is labelled with its counting unit — case count or reaction-record count. \
Use the unit it is labelled with. Never silently convert between the two."""

# Rule 7 is deliberately generic. The specific instruction "these are reaction records,
# never call them cases" lives in the reaction_analysis template, because that is the only
# section where it holds. Stated globally, it made the model describe the 68 fatal *cases*
# in the narrative summary as "reaction outcomes" — a section-local rule applied everywhere.


def _fmt_counts(d: dict, limit: int = None) -> str:
    items = list(d.items())
    if limit:
        items = items[:limit]
    return "\n".join(f"- {k}: {v}" for k, v in items)


def build_context(section_id: str, stats: dict) -> dict:
    """Pick the minimal stats slice a section's prompt needs."""
    period = f"{stats['reporting_period']['start']} to {stats['reporting_period']['end']}"

    if section_id == "introduction":
        return {"period": period, "total_cases": stats["total_cases"]}

    if section_id == "summary_tabulation":
        return {
            "period": period,
            "case_counts": stats["case_counts"],
            "seriousness_breakdown": stats["seriousness_breakdown"],
            "top_reactions": stats["top_reactions"],
        }

    if section_id == "narrative_summary":
        cc = stats["case_counts"]
        return {
            "period": period,
            "total_cases": stats["total_cases"],
            "serious": cc["serious"],
            "non_serious": cc["non_serious"],
            "fatal": stats["seriousness_breakdown"]["death"],
            "top_reactions": dict(list(stats["top_reactions"].items())[:5]),
            "top_serious_reactions": dict(list(stats["top_serious_reactions"].items())[:5]),
        }

    if section_id == "demographics":
        return {
            "sex": stats["demographics"]["sex"],
            "age_groups": stats["demographics"]["age_groups"],
            "age_null_in_year_unit": stats["demographics"]["age_null_in_year_unit"],
            "age_stats": stats["demographics"]["age_stats"],
            "top_countries": dict(list(stats["country_distribution"].items())[:10]),
            "country_field": stats["country_col_used"],
        }

    if section_id == "reaction_analysis":
        return {
            "top_reactions": stats["top_reactions"],
            "top_serious_reactions": stats["top_serious_reactions"],
            "outcomes": stats["outcomes"],
            "total_outcome_records": stats["total_outcome_records"],
            "total_cases": stats["total_cases"],
        }

    if section_id == "serious_cases":
        return {
            "period": period,
            "case_counts": stats["case_counts"],
            "seriousness_breakdown": stats["seriousness_breakdown"],
            "seriousness_sum": sum(stats["seriousness_breakdown"].values()),
            "expedite_criteria": stats["expedite_criteria"],
        }

    if section_id == "trends":
        return {"monthly_trend": stats["monthly_trend"]}

    raise ValueError(f"no context scoping defined for section '{section_id}'")


PROMPT_TEMPLATES = {
    "introduction": """Section: Introduction
Drug: {drug_name}
Reporting period: {period}
Total cases received in this period: {total_cases}

Write one short paragraph introducing this PADER: the drug, the reporting period, \
and that it covers spontaneous and study-sourced individual case safety reports \
received during this period.""",

    "summary_tabulation": """Section: Summary Tabulation of Serious Adverse Events
Reporting period: {period}
Serious cases: {case_counts[serious]}
Non-serious cases: {case_counts[non_serious]}

Seriousness criteria met (a case may meet more than one — counts are not mutually exclusive):
{seriousness_lines}

Top reported reactions (preferred term: reaction-record count):
{top_reactions_lines}

Write one short introductory paragraph for the tabulation table that follows this \
section, orienting the reader to what the counts represent. Do not restate every number.""",

    "narrative_summary": """Section: Narrative Summary and Analysis
Reporting period: {period}
Total cases: {total_cases}
Serious cases: {serious}
Non-serious cases: {non_serious}
Fatal cases (seriousnessdeath=yes): {fatal}  <- CASE count, not a reaction-record count.
   Describe these as cases, e.g. "{fatal} cases reported a fatal outcome".

Most reported reactions — ALL cases (preferred term: reaction-record count):
{top_reactions_lines}

Most reported reactions — SERIOUS cases only (preferred term: reaction-record count):
{top_serious_reactions_lines}

Write 2-3 paragraphs summarizing the overall safety experience during the reporting \
period. Note that nearly all cases were classified as serious — this is typical for \
spontaneous ICSR data and should not be characterized as an unusual finding. \
Include observations on both overall and serious-case reaction patterns.""",

    "demographics": """Section: Patient Demographics
Sex distribution (total must equal {sex_total} cases):
{sex_lines}
Age group distribution (based on {age_stats[n_reported]} cases with usable year-unit age;
{age_null_in_year_unit} case(s) had age unit=year but null age value and are excluded):
{age_groups_lines}
Age statistics (years, where reported): mean {age_stats[mean]}, median {age_stats[median]}, \
range {age_stats[min]}-{age_stats[max]}, reported in {age_stats[n_reported]} cases
Top reporting countries (by {country_field}):
{top_countries_lines}

Write one paragraph summarizing the demographic profile of reporters in this period. \
Mention that {age_null_in_year_unit} cases with age unit=year but missing age value \
were excluded from age statistics.""",

    "reaction_analysis": """Section: Reaction Analysis
IMPORTANT counting note: all counts below are individual reaction-record counts.
One case may report multiple reactions. Total outcome records ({total_outcome_records}) \
exceed total cases ({total_cases}) for this reason.
Do NOT call outcome figures "cases". Use "reaction outcome records" or "individual reaction outcomes".

Top reported reactions — ALL cases (preferred term: reaction-record count):
{top_reactions_lines}

Top reported reactions — SERIOUS cases only (preferred term: reaction-record count):
{top_serious_reactions_lines}

Reaction outcome distribution ({total_outcome_records} total reaction outcome records):
{outcomes_lines}

Write 3 paragraphs:
1. Most frequently reported reactions across all cases.
2. Most frequently reported reactions among serious cases specifically.
3. How reaction outcomes were distributed — explicitly state these are reaction-record \
counts, not case counts.""",

    "serious_cases": """Section: Serious Cases and 15-Day Alert Reports
Reporting period: {period}
Serious cases: {case_counts[serious]}
Non-serious cases: {case_counts[non_serious]}
Cases fulfilling expedited (15-day alert) criteria: {expedite_criteria[alert_cases]}
Cases not fulfilling expedited criteria: {expedite_criteria[non_alert]}

Seriousness criteria counts (a single case may satisfy more than one criterion;
the sum of criteria counts is {seriousness_sum}, which exceeds the {case_counts[serious]} \
serious cases — this is expected and must be explained in your text):
{seriousness_lines}

Write one paragraph describing the volume of serious cases and expedited reporting \
during this period. Explicitly state that seriousness criteria are not mutually exclusive \
and that one case may satisfy multiple criteria.""",

    "trends": """Section: Trends
Monthly case volume (year-month: count):
{monthly_trend_lines}

Write one paragraph noting any notable pattern in monthly reporting volume over the \
period. Do not speculate on causes for any variation; state only what the data shows.""",
}


def render_prompt(section_id: str, stats: dict) -> tuple[str, dict]:
    """Returns (prompt, context). The caller must validate against the returned
    context, not a fresh build_context() call — this function derives extra
    figures (sex_total) that end up in the prompt, and a separately built
    context would not contain them, so the model would be penalised for
    correctly quoting a number it was given."""
    ctx = build_context(section_id, stats)
    ctx["drug_name"] = config.DRUG_NAME

    if "seriousness_breakdown" in ctx:
        ctx["seriousness_lines"] = _fmt_counts(ctx["seriousness_breakdown"])
    if "top_reactions" in ctx:
        ctx["top_reactions_lines"] = _fmt_counts(ctx["top_reactions"])
    if "top_serious_reactions" in ctx:
        ctx["top_serious_reactions_lines"] = _fmt_counts(ctx["top_serious_reactions"])
    if "sex" in ctx:
        ctx["sex_lines"] = _fmt_counts(ctx["sex"])
        ctx["sex_total"] = sum(ctx["sex"].values())
    if "age_groups" in ctx:
        ctx["age_groups_lines"] = _fmt_counts(ctx["age_groups"])
    if "top_countries" in ctx:
        ctx["top_countries_lines"] = _fmt_counts(ctx["top_countries"])
    if "outcomes" in ctx:
        ctx["outcomes_lines"] = _fmt_counts(ctx["outcomes"])
    if "monthly_trend" in ctx:
        ctx["monthly_trend_lines"] = _fmt_counts(ctx["monthly_trend"])

    return PROMPT_TEMPLATES[section_id].format(**ctx), ctx


def render_deterministic(section_id: str, stats: dict) -> str:
    """Sections with no LLM involvement — direct Python-to-Markdown rendering."""
    if section_id == "data_limitations":
        ag_total = sum(stats["demographics"]["age_groups"].values())
        n_reported = stats["demographics"]["age_stats"]["n_reported"]
        null_age = stats["demographics"]["age_null_in_year_unit"]
        return "\n".join([
            "The following limitations apply to this analysis:",
            "",
            "**Expectedness:** Not assessed. No product label or Company Core Data Sheet (CCDS) "
            "was supplied with the dataset. Expectedness assessment requires a reference safety "
            "information document and is therefore out of scope for this Version 0 report.",
            "",
            "**System Organ Class (SOC):** Not assessed. The dataset contains Preferred Terms "
            "only. SOC codes are not present in the source data and have not been inferred.",
            "",
            "**Causality:** Not assessed. All reported reactions represent spontaneous or "
            "study-sourced adverse event reports. No causality relationship to the drug has "
            "been established by this analysis.",
            "",
            f"**Country field:** Geographic distribution uses the `{stats['country_col_used']}` "
            "field (country where the event occurred). The alternative field "
            "`primarysource_reportercountry` (reporter's country) was not used.",
            "",
            f"**Age data:** {null_age} case(s) had age unit=year but a null age value and are "
            f"excluded from all age statistics. Age groups are based on {n_reported} cases "
            f"(age groups total: {ag_total}).",
            "",
            "**Reaction and outcome counts:** Reaction and outcome figures are individual "
            "reaction-record counts, not case counts. Because one case may report multiple "
            "reactions, these totals exceed the total case count.",
        ])

    if section_id == "history_of_actions":
        return (
            "No safety-related action information was provided in the supplied dataset "
            "for this product during this period."
        )

    if section_id == "case_listing":
        rows = stats["case_listing"]
        header = "| Case ID | Country | Serious | Fatal | Sex | Age | Reactions | Outcome |"
        sep = "|---|---|---|---|---|---|---|---|"
        lines = [header, sep]
        for r in rows:
            lines.append(
                f"| {r['safetyreportid']} | {r[stats['country_col_used']]} | {r['serious']} | "
                f"{r['seriousnessdeath']} | {r['patient_patientsex']} | "
                f"{r['patient_patientonsetage']} | {r['patient_reaction_reactionmeddrapt']} | "
                f"{r['patient_reaction_reactionoutcome']} |"
            )
        return "\n".join(lines)

    raise ValueError(f"no deterministic renderer for section '{section_id}'")


if __name__ == "__main__":
    from data_engine import compute_stats
    stats = compute_stats(config.DATA_PATH)

    for sec in config.SECTIONS:
        if sec["deterministic"]:
            out = render_deterministic(sec["id"], stats)
            assert len(out) > 0
        else:
            out, ctx = render_prompt(sec["id"], stats)
            assert "{" not in out, f"unfilled placeholder in {sec['id']}: {out[:200]}"
            # Every number in the prompt must be reachable from the context the
            # validator will check against — otherwise the section can never pass.
            import validator
            unreachable = validator.validate_section(out, ctx, stats["all_reaction_names"])
            bad = [i for i in unreachable["issues"] if i.startswith("number")]
            assert not bad, f"{sec['id']}: prompt contains numbers absent from its own context: {bad}"
    print("OK — all", len(config.SECTIONS), "sections render without errors")
