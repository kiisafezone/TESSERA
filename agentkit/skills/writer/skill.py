def run(ctx):
    research = ctx.inputs["research"]
    lines = "\n".join(f"- {f['text']} [{f['kb_id']}]" for f in research["facts"])
    prompt = f"Write a short note on {research['topic']} using only these facts. Cite each one.\n{lines}"
    # Constraints go in the system message, not the user prompt.
    # Reason: the offline EchoProvider returns the user prompt verbatim,
    # so listing a banned phrase in the prompt would put that phrase
    # in the draft and guarantee a critic failure. A real provider
    # reads the system message; the echo provider ignores it.
    banned = ctx.meta("anti-slop").get("banned_phrases", [])
    banned_block = "\n".join(f"- {p}" for p in banned)
    system = (
        f"{ctx.prompt('system')}\n\n"
        f"Do not use any of these phrases:\n{banned_block}\n"
        f"Write plain sentences. No filler, no hype."
    )
    feedback = getattr(ctx, "feedback", None)
    if feedback and feedback.get("issues"):
        issues_block = "\n".join(f"- {i}" for i in feedback["issues"])
        system += (
            "\n\nThe previous draft was rejected for these reasons. "
            "Fix exactly these issues and nothing else:\n"
            f"{issues_block}"
        )
    text = ctx.provider.complete(system, prompt)
    citations = sorted({f["kb_id"] for f in research["facts"]})
    return {"output": {"text": text, "citations": citations}}
