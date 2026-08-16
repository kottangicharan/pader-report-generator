# PADER Generator (Version 0)

A pipeline that turns a 1,240-row ICSR line listing into a structured, evidence-backed
PADER-style report for a single drug.

The design premise in one sentence: **the LLM never sees the dataset and never does
arithmetic.** Python computes every number; the model receives a small, pre-approved
packet of those numbers per section and writes prose around them; a deterministic
validator then checks that every number and every reaction name in the generated text
actually came from that packet.

---

## 1. How to run it

```bash
pip install -r requirements.txt          # pandas, openpyxl, google-genai, python-dotenv
cp .env.example .env                     # then put your key in it: GEMINI_API_KEY=...
python main.py                           # regenerates report_output.md + evidence.json
```

**The dataset is not in this repo** — it's private and isn't redistributed here. Put an
ICSR line listing named `icsr_sample_*.csv` (or `.xlsx`) next to the code or one directory
up and it is found automatically; otherwise set `PADER_DATA_PATH=/path/to/file`. Both
`.csv` and `.xlsx` are accepted and produce identical figures for the same rows.

`python main.py` is interactive **by design** — the human review gate (§6) prompts
`[A]pprove / [R]egenerate / [E]dit / [S]kip` for each of the 10 sections. Press `A` ten
times for a straight-through run.

Every module also runs standalone as its own self-check, no API key needed for the
first three:

```bash
python data_validator.py      # Layer 0 checks against the real file
python data_engine.py         # Layer 1 stats + assertions on known-good figures
python context_assembler.py   # renders all 10 section prompts, fails on unfilled slots
python validator.py           # grounding validator: 1 passing + 2 failing fixtures
python llm_client.py          # API smoke test (needs GEMINI_API_KEY)
```

---

## 2. Architecture

```mermaid
flowchart TD
    CSV[("ICSR line listing<br/>1,240 rows / 1,150 cases")]

    subgraph L0["Layer 0 — Validate (deterministic)"]
        DV["data_validator.py<br/>columns, dedup, dates, flag domains<br/>WARNING passes · ERROR halts"]
    end

    subgraph L1["Layer 1 — Analyze (deterministic)"]
        DE["data_engine.py<br/>pandas: counts, breakdowns, trends<br/>→ single stats dict"]
        INV["main.check_invariants<br/>structural + config.EXPECTED<br/>halts before any LLM call"]
    end

    subgraph L2["Layer 2 — Assemble context"]
        BC["context_assembler.build_context<br/>minimal stats slice per section"]
        RP["context_assembler.render_prompt<br/>section-specific template"]
    end

    subgraph L3["Layer 3 — Generate + verify"]
        LLM["llm_client.py → Gemini<br/>prose only, temp 0.2"]
        VAL["validator.py<br/>every number + reaction name<br/>must trace to the packet"]
    end

    HR{{"Human review<br/>Approve / Regenerate / Edit / Skip"}}
    OUT["report_output.md"]
    EV["evidence.json<br/>packet + dataset hash + model"]

    CSV --> DV --> DE --> INV --> BC --> RP --> LLM --> VAL
    VAL -->|"fail → retry with issues<br/>(max 2)"| LLM
    VAL --> HR
    INV -.->|"3 sections skip<br/>the LLM entirely"| HR
    HR -->|regenerate| LLM
    HR --> OUT
    INV --> EV

    style L0 fill:#e8f0fe,stroke:#4285f4
    style L1 fill:#e8f0fe,stroke:#4285f4
    style L2 fill:#fff4e5,stroke:#f9ab00
    style L3 fill:#fce8e6,stroke:#ea4335
```

See [architecture.md](architecture.md) for the per-section sequence diagram and file map.

| File | Layer | Role |
|---|---|---|
| `config.py` | — | Report metadata, section registry, expected invariants. The extension seam. |
| `data_validator.py` | 0 | Structural checks on the raw file before anything trusts it. |
| `data_engine.py` | 1 | All arithmetic. Every number in the report is computed here. |
| `context_assembler.py` | 2 | Per-section context scoping + prompt templates. |
| `llm_client.py` | 3 | One function, one provider. No framework. |
| `validator.py` | 3 | Deterministic grounding check on generated text. |
| `report_generator.py` | 3 | Generate → validate → retry → human review loop. |
| `main.py` | — | Orchestration + invariants + evidence packet. |

---

## 3. Where AI is used vs. deterministic code

**Deterministic (Python) — everything countable:**

| Analysis | Where |
|---|---|
| Case dedup (1,240 rows → 1,150 cases, latest version wins) | `data_engine.load_cases` |
| Total / serious / non-serious | `data_engine.compute_stats` |
| Seriousness criteria breakdown (6 non-exclusive flags) | `compute_stats` |
| 15-day alert (`fulfillexpeditecriteria`) counts | `compute_stats` |
| Age bucketing, sex, country distribution | `compute_stats` |
| Top reactions — all cases and serious-only, separately | `compute_stats` |
| Outcome distribution | `compute_stats` |
| Monthly trend | `compute_stats` |
| Full 1,150-row case listing table | `context_assembler.render_deterministic` |
| Data-limitations and history-of-actions sections | `render_deterministic` |

**AI (Gemini `gemini-3.1-flash-lite`, temperature 0.2) — prose only:**
turning an approved packet of figures into neutral regulatory sentences for the 7
narrative sections.

**Why this split.** Every item above is exact in pandas and only approximate in an LLM.
A model asked to count 1,150 case IDs will sometimes say 1,149 and never tell you which
time. Worse, the failure is silent and plausible — precisely the failure mode a
regulatory document cannot absorb. So the model is given the answer and asked only to
phrase it. Its actual value-add here is judgement that isn't countable: choosing how to
frame "1,148 of 1,150 cases are serious" so it reads as a property of spontaneous
reporting rather than an alarm, and keeping observation separate from interpretation as
regulatory-writing convention demands.

Three sections use **no LLM at all** — the case listing, the data-limitations
disclosures, and history-of-actions. These are pure renderings of known facts, so a
language model could only introduce error. `config.SECTIONS` marks them
`"deterministic": True` and `report_generator` routes them around the model entirely.
The "History of Actions" text is fixed prose stating that no action data was supplied,
which is the safest accurate statement given that gap, and exactly what an LLM would be
tempted to embellish.

---

## 4. Prompts and context design

**What lives in the system instruction** (stable across every section — the rules that
never change): role, the seven grounding constraints. Verbatim from
`context_assembler.SYSTEM_PROMPT`:

```
You are a senior regulatory medical writer generating sections of a Periodic Adverse
Drug Experience Report (PADER) for ExampleDrug, in accordance with FDA requirements
under 21 CFR 314.80.

Rules:
1. Use ONLY the data provided below. Do not infer or fabricate anything not explicitly present.
2. Use a neutral, regulatory tone. No marketing language.
3. Present observations, not conclusions. Say "X was reported" not "X was caused by ExampleDrug".
4. Every number you write must exactly match the data provided, character for character.
5. Do not speculate on causality unless the data explicitly supports it.
6. Output plain prose paragraphs only — no headers, no markdown, no bullet lists unless asked.
7. Every figure is labelled with its counting unit — case count or reaction-record count.
   Use the unit it is labelled with. Never silently convert between the two.
```

Rule 7 is deliberately *generic*, and that was a fix rather than an accident. It originally
read "outcome figures are reaction-record counts, never call them cases" — true for the
Reaction Analysis section and false everywhere else. Stated globally, it made the model
describe the 75 fatal **cases** in the Narrative Summary as "75 individual reaction
outcomes": a section-local rule, applied where it did not hold, producing a confidently
wrong unit. The specific instruction now lives only in the `reaction_analysis` template.
This is the clearest example in the codebase of the system-vs-section split doing real
work — a global prompt is not a free place to put a rule.

**What gets assembled per section**: the figures themselves, plus the instruction
specific to that section. Two functions do this and they are deliberately separate:

- `build_context(section_id, stats)` — picks the **minimal slice** of the stats dict
  that section needs. The Trends section gets `monthly_trend` and nothing else. The
  Demographics section never sees reaction counts.
- `render_prompt(section_id, stats)` — formats that slice into the section's template.

`render_prompt` returns **both** the prompt and the context it actually used, and
`report_generator` validates against that returned object. This matters more than it
looks: `render_prompt` derives extra figures while formatting (`sex_total` = 1150, which
appears in the Demographics prompt but is not a value in the stats slice). An earlier
version had `report_generator` call `build_context` a second time to get the check
target, so the prompt contained 1150 and the validator's copy did not — the Demographics
section was penalised on every run for correctly quoting a number it had been given.
Returning one object makes "what the model was allowed to say" and "what the model is
checked against" the same thing by construction rather than by convention.

**A real assembled prompt** (Narrative Summary, exactly as sent):

```
Section: Narrative Summary and Analysis
Reporting period: 2024-12-27 to 2025-12-26
Total cases: 1150
Serious cases: 1148
Non-serious cases: 2
Fatal cases (seriousnessdeath=yes): 75  <- CASE count, not a reaction-record count.
   Describe these as cases, e.g. "75 cases reported a fatal outcome".

Most reported reactions — ALL cases (preferred term: reaction-record count):
- Acute kidney injury: 88
- Drug ineffective: 61
- Hypotension: 51
- Drug interaction: 47
- Dyspnoea: 42

Most reported reactions — SERIOUS cases only (preferred term: reaction-record count):
- Acute kidney injury: 88
- Drug ineffective: 60
- Hypotension: 51
- Drug interaction: 47
- Dyspnoea: 42

Write 2-3 paragraphs summarizing the overall safety experience during the reporting
period. Note that nearly all cases were classified as serious — this is typical for
spontaneous ICSR data and should not be characterized as an unusual finding. Include
observations on both overall and serious-case reaction patterns.
```

Note what is *not* in it: no raw CSV, no other section's figures, no MedDRA vocabulary,
no general PADER guidance. ~180 tokens of data. All seven templates are in
`context_assembler.PROMPT_TEMPLATES`.

**Section-specific instructions carry the domain traps.** Three examples where the
template does real work:

- *Reaction Analysis* leads with a counting note — outcome records (3,780) exceed cases
  (1,150) because one case has many reactions — and forbids the word "cases" for those
  figures. Without it the model writes "1,280 cases recovered", which is wrong by a
  factor the reader cannot detect.
- *Serious Cases* states that the seriousness criteria sum (1,780) exceeds the serious
  case count (1,148) and **requires the output to explain why**. The flags are
  independent, not a partition.
- *Narrative Summary* pre-empts the model editorialising about 99.8% seriousness.

The `Drug ineffective` count differs between the two reaction lists — 61 across all
cases, 60 among serious only, because one non-serious case reported it. Both figures are
computed and surfaced separately (`drug_ineffective_all_cases` /
`drug_ineffective_serious_only`) rather than reconciled, so the discrepancy is visible
instead of quietly averaged away.

---

## 5. How the system stays grounded

Four independent gates, each one deterministic:

1. **Pre-analysis validation** (`data_validator.py`) — required columns, dedup accounting
   (1,240 → 1,150, 90 dropped), date parsing, missing-value census, and domain checks on
   the yes/no flag columns. Warnings pass through and are recorded; errors halt.

2. **Invariants before generation** (`main.check_invariants`) — asserts age groups sum to
   `n_reported`, the case listing has one row per case, and serious + non-serious equals
   total. Then it checks `config.EXPECTED` (1,150 cases / 1,148 serious / 75 deaths /
   47 drug-interaction reactions). A silently swapped input file fails here rather than
   producing a wrong-but-plausible report.

3. **Context scoping** — the model is structurally unable to cite a number it wasn't
   given, because it is never given the dataset. `python context_assembler.py` additionally
   asserts, for all 10 sections, that every number appearing in a rendered prompt is
   reachable from that section's own validation context. This catches
   prompt/validator drift statically, before any API call — it is what surfaced the
   Demographics and Trends bugs described above.

4. **Post-generation verification** (`validator.py`) — the honest one. Every numeric
   token in the generated text is extracted and matched against the numbers in that
   section's context packet; anything unmatched is an issue. Every capitalised phrase
   ending in a medical-sounding word (`injury`, `failure`, `-itis`, `-aemia`, …) is
   checked against the dataset's own reaction vocabulary; unknown terms are flagged as
   possible fabrications. On failure, `report_generator` re-prompts with the specific
   issues appended, up to twice, then surfaces the still-failing text to the human with
   the issues shown rather than silently accepting it.

Integers under 50 are tolerated unconditionally — "15-day", "2-3 paragraphs", ordinals.
This is a deliberate false-negative: a fabricated small count would slip through. It
buys a validator that doesn't cry wolf on every sentence, which matters more, because a
noisy validator gets ignored. Anything at the magnitude that would actually mislead a
regulator (case counts, reaction counts) is fully checked.

**Traceability.** `evidence.json` is regenerated on every run and contains the complete
analysis packet, the data-quality report, the dataset SHA-256 prefix, the model ID, and
the section list. Any figure in `report_output.md` can be found in it, and the hash says
which file produced it.

---

## 6. Human control

`report_generator.generate_section` blocks on every section — LLM-written and
deterministic alike — showing the generated text, the validation verdict, and any
unresolved issues, then offering:

```
[A]pprove  [R]egenerate  [E]dit manually  [S]kip
```

Regenerate re-calls the model with the same packet; Edit takes replacement text from
stdin; Skip omits the section from the report entirely. Nothing reaches
`report_output.md` without an explicit approval. It is a CLI because that is the
smallest thing that actually gates the output — the real version is the same state
machine behind a web queue, with the approval decision and reviewer identity persisted
into `evidence.json` alongside the figures.

---

## 7. How I'd evaluate this at 1,000 reports

Eyeballing one report doesn't scale, and neither does an LLM judge as the primary
signal. Tiered, cheapest-first:

**Tier 1 — assertions, every run, must pass (already in the pipeline).** Layer-0
validation, structural invariants, and the numeric/vocabulary validator. These are free
and catch the failures that matter most. At 1,000 reports the metric is the pass rate on
first generation: it should be near-total, and a dip is a regression signal on the
prompt or the model version.

**Tier 2 — claim-level recall, the gap I'd close first.** The current validator proves
no *unsupported* number appears. It does not prove every *supplied* number appears, nor
that numbers are attached to the right subject — "1,148 non-serious cases" passes today,
because both tokens are in the packet. The fix is to make each template declare the
figures its output must contain and the assertion each one must satisfy, then check the
rendered text against that contract. Concretely, `serious_cases: 1148` becomes a
required claim, and a regex or a small extraction step confirms it appears adjacent to
"serious". That turns grounding from "nothing invented" into "nothing invented **and**
nothing dropped or misattributed", which is the claim a regulatory reviewer actually
needs.

**Tier 3 — golden-set regression.** Freeze ~20 datasets with hand-verified expected
figures; assert the analysis layer reproduces them exactly. This is where the real
correctness risk lives, because Layer 1 is where a wrong number is *born* — a
misunderstood dedup rule or a wrong age-unit filter poisons everything downstream and no
amount of prose checking catches it. Deterministic, so it runs in CI on every change.

**Tier 4 — LLM-as-judge on style only,** sampled, never on facts. Neutral tone? Any
causal language the packet doesn't support? Observation vs. interpretation kept
separate (the §2 distinction)? Facts are Tiers 1–3's job; a judge model is not more
trustworthy than the generator on arithmetic.

**Tier 5 — human spot-audit** on a stratified sample, with disagreements fed back as new
Tier-1 rules. The point of the tiers is that human attention gets spent only where the
cheap gates can't reach.

---

## 8. Known limitations

- **Claim recall is unverified.** As above: the validator catches invented figures, not
  omitted or misattributed ones. Biggest correctness gap; Tier 2 above is the fix.
- **Reaction-name checking is a keyword heuristic**, not NER — it flags capitalised
  phrases of up to three words ending in an adverse-event-sounding word, against the
  dataset's own vocabulary. Two known holes: a fabricated term with no matching suffix is
  missed, and a fabricated term longer than three words is missed. The three-word cap is
  deliberate — MedDRA preferred terms are short, whereas longer matches were sentence
  fragments ("These figures represent reaction") that flagged valid text and burned a
  retry on most runs. Marked with a `ponytail:` comment in `validator.py`; a real MedDRA
  PT list would replace the whole heuristic.
- **Numbers under 50 are not validated** (see §5 above). Deliberate, documented, and the reason
  small counts should not be quoted from this report without checking `evidence.json`.
- **Expectedness / labelledness not assessed.** No CCDS or product label was supplied, so
  the labelled/unlabelled split that a real PADER 15-day alert tabulation needs cannot be
  computed. Stated explicitly in the report's Data Limitations section rather than
  guessed. A real PADER's "Serious, Unlabelled" rows are *not* reproducible from this
  dataset alone, and I did not fabricate them.
- **No System Organ Class analysis.** The dataset has Preferred Terms only. SOC groupings
  are not inferred — a fuller PADER groups by SOC, this one reports at PT level and
  says why.
- **Country is `occurcountry`**, not `primarysource_reportercountry`. They differ
  occasionally; the choice is recorded in the report and in `evidence.json` rather than
  left implicit.
- **No causality or signal detection.** Trends are reported as volume observations with no
  significance claim — out of scope for a single-period volume report.
- **Single reporting period.** No previous-period comparison, so "cumulative" columns and
  period-over-period deltas are out of scope.
- **`config.EXPECTED` is dataset-specific** and will fail loudly on a different file.
  That is the intent — empty the dict to run on new data — but it does mean the pipeline
  is not zero-config portable.
- **Human review is CLI-blocking**, so the pipeline can't run unattended; and approval
  decisions are not yet persisted into `evidence.json`.
- **95 cases have no age and 31 no sex.** Reported as denominators throughout (age stats
  cover 1,055 cases, not 1,150) rather than silently dropped.

---

## 9. The real test: what survives PSUR / PBRER / DSUR?

**Unmodified:** `data_validator.py`, `data_engine.py`, `llm_client.py`, `validator.py`,
`report_generator.py`, and `main.py`. That's the whole engine — validation, all the
arithmetic, generation, grounding, retry, and human review are report-type agnostic
already. None of them contain the word "PADER".

**Config only:** a new report type is a new `SECTIONS` list in `config.py`. PSUR reuses
the same case counts, seriousness breakdown, and demographics from `compute_stats` —
that logic is written once and is already shared across seven PADER sections, so a
second report type consuming it costs nothing.

**Genuinely new code:** the section's context slice and prompt template — which is the
irreducible part, since a new section by definition needs different evidence and
different instructions.

The honest weak point is `context_assembler.build_context`: it is an if-chain keyed on
`section_id`, so adding sections means editing a function rather than adding data. That
is fine at 10 sections and wrong at 50. The fix is mechanical and is the core of
[version1/DESIGN.md](version1/DESIGN.md) — sections declare their evidence requirements
as data (`"requires": ["case_counts", "top_reactions"]`), analyses register themselves by
name, and the assembler becomes a generic lookup that no longer needs to know any section
exists. That change deletes code rather than adding it, which is the sign it's the right
one.
