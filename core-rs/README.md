# core-rs (planned)

Rust owns the hot path: parsing, validation, fast search. It never owns the agent loop.

## Contract

A CLI. JSON on stdin, JSON on stdout. Python never links against it.

```
agentkit-core validate   stdin: {"root": "."}                  stdout: {"ok": bool, "errors": [string]}
agentkit-core search     stdin: {"root": ".", "query": "..."}  stdout: {"hits": [{"path", "score"}]}
```

`validate` must return exactly what `python -m orchestrator validate` returns for the same tree.
`orchestrator/validate.py` is the reference implementation. Conformance fixtures will live in `tests/fixtures/`.
