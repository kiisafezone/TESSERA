import re

from orchestrator.validate import read_markdown


def run(ctx):
    topic = ctx.run_inputs["topic"]
    words = re.findall(r"[a-z0-9]+", topic.lower())
    facts = []
    for path in sorted((ctx.root / "kb").glob("*.md")):
        meta, body = read_markdown(path)
        low = body.lower()
        if not words or not all(w in low for w in words):
            continue
        for line in body.splitlines():
            if line.startswith("- "):
                facts.append({"text": line[2:].strip(), "source": meta["source"], "kb_id": meta["id"]})
    return {"output": {"topic": topic, "facts": facts}}
