# Architecture

Three diagrams: components and data flow, the lifecycle of a single section, and the
grounding chain for one sentence.

---

## 1. Components and data flow

The organising principle is a **trust boundary**. Everything left of it is exact and
verifiable; the LLM sits to the right of it and receives only what has already been
computed and approved.

```mermaid
flowchart LR
    subgraph DET["DETERMINISTIC — exact, verifiable, no model involved"]
        direction TB
        F[("ICSR line listing<br/>.csv or .xlsx<br/>1,240 rows")]
        V["<b>data_validator.py</b><br/>required columns<br/>dedup accounting<br/>date parsing<br/>flag domain checks"]
        E["<b>data_engine.py</b><br/>dedup 1,240 → 1,150<br/>all counts + breakdowns<br/>trends, case listing"]
        I["<b>main.check_invariants</b><br/>structural asserts<br/>+ config.EXPECTED"]
        S[("stats dict<br/>single source of<br/>every number")]
        F --> V --> E --> I --> S
    end

    subgraph CTX["CONTEXT ASSEMBLY — decides what the model may see"]
        direction TB
        B["<b>build_context</b><br/>minimal slice per section"]
        R["<b>render_prompt</b><br/>section template"]
        B --> R
    end

    subgraph GEN["GENERATION — prose only"]
        direction TB
        L["<b>llm_client.py</b><br/>Gemini · temp 0.2"]
        VA["<b>validator.py</b><br/>numbers ⊆ packet?<br/>reactions ⊆ vocabulary?"]
        L --> VA
        VA -->|"issues → retry ×2"| L
    end

    subgraph OUT["OUTPUT"]
        direction TB
        H{{"<b>Human review</b><br/>A / R / E / S"}}
        M["report_output.md"]
        J["evidence.json"]
        H --> M
    end

    S --> B
    R --> L
    S -.->|"packet reused as<br/>the check target"| VA
    VA --> H
    S ==>|"3 deterministic sections<br/>bypass the model"| H
    S --> J
    H -->|regenerate| L

    style DET fill:#e8f0fe,stroke:#4285f4,stroke-width:2px
    style CTX fill:#fff4e5,stroke:#f9ab00,stroke-width:2px
    style GEN fill:#fce8e6,stroke:#ea4335,stroke-width:2px
    style OUT fill:#e6f4ea,stroke:#34a853,stroke-width:2px
```

The dotted line is the load-bearing one: `render_prompt` returns the prompt **and** the
context it used, and the validator checks against that same object. "What the model was
allowed to say" and "what the model is checked against" cannot drift apart, because they
are one object. Building the check target with a second, independent call is exactly the
bug this arrangement exists to prevent — see [README §4](README.md#4-prompts-and-context-design).

---

## 2. Lifecycle of one section

```mermaid
sequenceDiagram
    participant M as main.py
    participant RG as report_generator
    participant CA as context_assembler
    participant LLM as llm_client → Gemini
    participant VAL as validator
    participant HU as Human

    M->>RG: generate_section(section, stats)

    alt section["deterministic"] is True
        RG->>CA: render_deterministic(id, stats)
        CA-->>RG: markdown, straight from stats
        Note over LLM: model never called
    else narrative section
        RG->>CA: render_prompt(id, stats)
        CA-->>RG: (prompt, context) — one object, no drift

        loop up to 3 attempts
            RG->>LLM: SYSTEM_PROMPT + prompt
            LLM-->>RG: prose
            RG->>VAL: validate_section(text, packet, vocabulary)
            alt passed
                VAL-->>RG: ok
            else issues found
                VAL-->>RG: ["number '9999' not in source data", ...]
                Note over RG: issues appended to prompt,<br/>model asked to fix
            end
        end
    end

    RG->>HU: text + validation verdict + unresolved issues
    HU-->>RG: A / R / E / S
    Note over HU: Regenerate loops back to the model.<br/>Skip drops the section entirely.
    RG-->>M: approved text, or None
```

Failing validation twice does **not** silently drop the section — the still-failing text
reaches the human with its issues printed, so a reviewer decides. The system never
quietly accepts text it could not verify.

---

## 3. The grounding chain, one sentence end to end

**Step 1 — raw rows.** 1,240 rows, some sharing a `safetyreportid` across follow-up
versions.

```
safetyreportid: 25978327   safetyreportversion: 1   receivedate: 20250416
patient_patientonsetage: 90   patient_patientsex: female   occurcountry: eu
patient_reaction_reactionmeddrapt: Renal failure,Hypotension
serious: serious   seriousnessdeath: yes
patient_reaction_reactionoutcome: fatal,recovered/resolved
```

**Step 2 — deterministic analysis** (`data_engine.compute_stats`, pandas, no model):

```
total_cases: 1150          # unique safetyreportid, latest version wins (1,240 rows in)
serious: 1148  non_serious: 2
seriousness_breakdown.death: 75
top_reactions: {Acute kidney injury: 88, Drug ineffective: 61, Hypotension: 51, ...}
```

**Step 3 — the assembled packet** the model actually receives for this section — not the
CSV, not a vague instruction (full text in [README §4](README.md#4-prompts-and-context-design)):

```
Section: Narrative Summary and Analysis
Reporting period: 2024-12-27 to 2025-12-26
Total cases: 1150
Serious cases: 1148
Non-serious cases: 2
Fatal cases (seriousnessdeath=yes): 75  <- CASE count, not a reaction-record count
Most reported reactions — ALL cases: Acute kidney injury: 88, Drug ineffective: 61, ...
Instructions: 2-3 paragraphs; nearly all cases serious is typical for spontaneous
ICSR data and should not be characterised as unusual; observations, not conclusions.
```

**Step 4 — generated output** (`report_output.md`):

> "During the reporting period of 2024-12-27 to 2025-12-26, a total of 1150 cases were
> received for ExampleDrug. Of these, 1148 cases were classified as serious, while 2 cases
> were classified as non-serious."

**Step 5 — verification** (`validator.py`, deterministic): tokens `2024`, `12`, `27`,
`2025`, `26`, `1150`, `1148`, `2` are each matched against the step-3 packet. All
present. `ExampleDrug` is not a capitalised medical-suffix phrase, so the vocabulary check
passes. Section approved for human review.

Every number in step 4 traces to step 2. None of it is the model's arithmetic, and the
chain is machine-checked rather than trusted.

---

## 4. File map

| File | Lines | Layer | Responsibility |
|---|---:|---|---|
| `config.py` | ~45 | — | Drug metadata, data path resolution, section registry, expected invariants |
| `data_validator.py` | ~170 | 0 | Structural validation of the raw file; WARNING passes, ERROR halts |
| `data_engine.py` | ~165 | 1 | `read_table` (csv/xlsx), `load_cases` (dedup), `compute_stats` (all arithmetic) |
| `context_assembler.py` | ~290 | 2 | `SYSTEM_PROMPT`, `build_context`, `render_prompt`, `render_deterministic` |
| `llm_client.py` | ~38 | 3 | Single `generate()` call to Gemini |
| `validator.py` | ~80 | 3 | `validate_section` — numeric and vocabulary grounding checks |
| `report_generator.py` | ~65 | 3 | Generate → validate → retry → human review state machine |
| `main.py` | ~95 | — | Orchestration, `check_invariants`, `write_evidence` |

Each module's `__main__` block is its own self-check — see [README §1](README.md#1-how-to-run-it).

No framework. LangChain/LlamaIndex would add an abstraction layer over eight sequential
function calls, and RAG would add retrieval over a corpus that fits in a dict. Neither
earns its keep at this size; both would make the grounding chain above harder to trace.
