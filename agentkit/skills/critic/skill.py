MIN_WORDS = 15


def run(ctx):
    draft = ctx.inputs["draft"]
    text = draft["text"]
    low = text.lower()
    issues = []
    if len(text.split()) < MIN_WORDS:
        issues.append(f"shorter than {MIN_WORDS} words")
    hits = [p for p in ctx.meta("anti-slop").get("banned_phrases", []) if p.lower() in low]
    issues.extend(f"banned phrase: {p}" for p in hits)
    missing = [c for c in draft["citations"] if f"[{c}]" not in text]
    if not draft["citations"] or missing:
        issues.append("missing citations")
    passed = not issues
    result = {"output": {"score": round(max(0, (3 - len(issues)) / 3), 2), "passed": passed, "issues": issues}}
    if not passed:
        result["next_step"] = "draft"
    return result
