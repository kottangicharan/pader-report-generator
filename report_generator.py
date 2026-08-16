"""Layer 3: generate -> validate -> retry -> human review -> assemble."""
import context_assembler as ctx_mod
import llm_client
import validator

MAX_RETRIES = 2


def _human_review(title: str, text: str, validation: dict) -> str:
    print(f"\n{'=' * 60}\nSection: {title}\n{'=' * 60}")
    print(text)
    print("\n-- Validation " + "-" * 46)
    if validation is None:
        print("(deterministic section — no LLM validation)")
    elif validation["passed"]:
        print("PASSED")
    else:
        print("FAILED (max retries reached):")
        for issue in validation["issues"]:
            print(f"  - {issue}")
    print("-" * 60)

    while True:
        choice = input("[A]pprove  [R]egenerate  [E]dit manually  [S]kip > ").strip().lower()
        if choice in ("a", "r", "e", "s"):
            return choice
        print("please enter A, R, E, or S")


def generate_section(section: dict, stats: dict) -> str | None:
    """Returns the approved text for a section, or None if skipped."""
    if section["deterministic"]:
        text = ctx_mod.render_deterministic(section["id"], stats)
        choice = _human_review(section["title"], text, None)
        return None if choice == "s" else text

    prompt, context = ctx_mod.render_prompt(section["id"], stats)
    validation = None
    text = ""

    for attempt in range(MAX_RETRIES + 1):
        text = llm_client.generate(ctx_mod.SYSTEM_PROMPT, prompt, temperature=0.2)
        validation = validator.validate_section(text, context, stats["all_reaction_names"])
        if validation["passed"]:
            break
        print(f"  section '{section['id']}' attempt {attempt + 1} failed: {validation['issues']}")
        prompt += f"\n\nPREVIOUS ATTEMPT HAD THESE ISSUES — FIX THEM:\n" + "\n".join(validation["issues"])

    while True:
        choice = _human_review(section["title"], text, validation)
        if choice == "a":
            return text
        if choice == "s":
            return None
        if choice == "e":
            print("Enter replacement text, end with a line containing only 'END':")
            lines = []
            while (line := input()) != "END":
                lines.append(line)
            return "\n".join(lines)
        if choice == "r":
            text = llm_client.generate(ctx_mod.SYSTEM_PROMPT, prompt, temperature=0.2)
            validation = validator.validate_section(text, context, stats["all_reaction_names"])
