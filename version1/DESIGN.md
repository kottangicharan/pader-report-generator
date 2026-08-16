# Version 1 — Design Doc

Version 0 works and is honest about its numbers. This is the one change that would let it
grow past PADER, plus what that change unlocks.

---

## The one thing that has to change

`context_assembler.build_context()` is an if-chain keyed on `section_id`. Adding a
section means editing a function. Everything else in Version 0 — validation, the stats
engine, the LLM client, the grounding validator, the retry loop, the human review state
machine — is already report-type agnostic and would survive a PSUR request untouched.

So the fix is narrow: **make a section's evidence requirement data rather than code.**

**Today** (imperative, must be edited):

```python
if section_id == "demographics":
    return {"sex": stats["demographics"]["sex"], "age_groups": ..., "top_countries": ...}
```

**Version 1** (declarative, config only):

```python
{"id": "demographics", "title": "Patient Demographics",
 "requires": ["sex_distribution", "age_groups", "country_distribution"],
 "template": "demographics.txt", "rules": ["neutral_tone", "no_causality"]}
```

`build_context` becomes a four-line lookup over a registry and never needs to know a
section exists. Analyses register themselves by name:

```python
@analysis("age_groups", depends_on=["cases"])
def age_groups(cases): ...
```

That single inversion is what makes the rest of the list cheap.

---

## Target architecture

```mermaid
flowchart TD
    subgraph CFG["CONFIG + DATA — where new report types are added"]
        RT["report_types/<br/>pader.yaml · psur.yaml · dsur.yaml<br/><i>sections, requires, rules</i>"]
        TPL["templates/<br/>one prompt file per section"]
    end

    subgraph ENG["ENGINE — unchanged across report types"]
        AR["<b>Analysis registry</b><br/>@analysis('serious_case_counts')<br/>name → function + deps"]
        RES["<b>Resolver</b><br/>union of section requires<br/>→ topological order<br/>→ run each analysis once"]
        CA["<b>Context assembler</b><br/>generic lookup:<br/>section.requires → results"]
        GEN["<b>Generator</b><br/>llm_client + validator<br/>+ retry + human gate"]
    end

    subgraph OUT["OUTPUT"]
        REP["report.md"]
        EVD["evidence.json<br/><i>claim → analysis → row ids</i>"]
        RUN["run manifest<br/><i>dataset hash · analysis versions</i><br/><i>prompt hashes · model id</i>"]
    end

    EVAL["<b>Eval harness</b><br/>golden datasets<br/>claim-recall contracts<br/>style judge"]

    RT --> RES
    RT --> CA
    TPL --> CA
    AR --> RES --> CA --> GEN
    GEN --> REP
    GEN --> EVD
    GEN --> RUN
    EVD --> EVAL
    RUN --> EVAL
    EVAL -.->|regressions| AR

    style CFG fill:#fff4e5,stroke:#f9ab00,stroke-width:2px
    style ENG fill:#e8f0fe,stroke:#4285f4,stroke-width:2px
    style OUT fill:#e6f4ea,stroke:#34a853,stroke-width:2px
    style EVAL fill:#fce8e6,stroke:#ea4335,stroke-width:2px
```

Adding DSUR = one YAML file and a handful of templates. No engine code.

---

## What each capability costs once the inversion is done

| Capability | How it falls out |
|---|---|
| **Section dependencies** | The `requires` list *is* the dependency declaration. |
| **Reusable analyses** | `serious_case_counts` registers once; PADER, PSUR and DSUR all name it. The resolver takes the union of requirements and runs each analysis exactly once per report. |
| **Configurable instructions** | `rules` per section composes the system prompt from named fragments instead of one global string. PSUR needs benefit-risk framing PADER must not have. |
| **Versioning** | Already half-built — `evidence.json` records dataset hash, model and section list. Add analysis-function and prompt-template hashes and any report is fully reproducible. |
| **Evidence tracing** | Analyses return `(value, contributing_row_ids)` instead of bare values. The packet carries the ids through to `evidence.json`, so "1,148 serious cases" resolves to the 1,148 `safetyreportid`s behind it. Click-through is then a rendering problem, not a data problem. |
| **Section regeneration** | Sections are already independent by construction — regenerate one by re-running its `requires` set. |
| **Previous-period comparison** | A second dataset through the same resolver; a `delta` analysis takes both. This is what makes "cumulative" columns and trend claims possible. |

---

## Build order

1. **Analysis registry + resolver.** Everything else depends on it. Mechanical refactor of
   existing `compute_stats` internals — the arithmetic doesn't change, only how it's
   addressed.
2. **Claim-recall contracts** (README §7, Tier 2). The largest *correctness* gap, not just
   the largest architecture gap. Version 0 proves no invented number appears; it does not
   prove every supplied number appears attached to the right subject. Sections declare
   required claims; the validator checks presence and adjacency, turning grounding from
   "nothing invented" into "nothing invented, dropped, or misattributed".
3. **Row-id evidence tracing.** Cheap once analyses are functions with a uniform
   signature, and it is what makes a reviewer able to audit rather than trust.
4. **Golden-set regression harness.** ~20 datasets with hand-verified figures, asserted in
   CI. Layer 1 is where a wrong number is *born*; no amount of prose checking catches a
   bad dedup rule.
5. **A second report type** — PSUR — as the actual proof. If it costs more than a YAML
   file and some templates, step 1 wasn't finished.

---

## What I would deliberately still not build

Agents, an LLM router deciding which analyses to run, or RAG over the dataset. The
analyses a report needs are known at authoring time and belong in config; a model
choosing them at runtime replaces a reviewable declaration with a non-deterministic one,
in a document that has to be defensible to a regulator. Retrieval over 1,150 rows that
fit in a dict is a lookup wearing a costume.

The model's job stays exactly where Version 0 put it: interpreting and phrasing evidence
someone else computed.
