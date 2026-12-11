def run(ctx):
    research = ctx.inputs["research"]
    lines = "\n".join(f"- {f['text']} [{f['kb_id']}]" for f in research["facts"])
    prompt = f"Write a short note on {research['topic']} using only these facts. Cite each one.\n{lines}"
    text = ctx.provider.complete(ctx.prompt("system"), prompt)
    citations = sorted({f["kb_id"] for f in research["facts"]})
    return {"output": {"text": text, "citations": citations}}
