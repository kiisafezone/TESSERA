"""Schema validation. schemas/ is the law: if a file does not validate, nothing loads.

core-rs/ will implement the same contract in Rust. This module is the reference.
"""
from __future__ import annotations

import fnmatch
import json
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

GOVERNED_EXT = {".md", ".yaml", ".yml", ".json"}
REQUIRED_FILES = ("guardrails/limits.yaml", "guardrails/approvers.yaml", "guardrails/enforce.py")


class ValidationFailure(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


def jsonable(obj):
    """YAML turns 2026-12-11 into a date. Schemas want strings."""
    return json.loads(json.dumps(obj, default=lambda o: o.isoformat() if hasattr(o, "isoformat") else str(o)))


def read_markdown(path) -> tuple[dict, str]:
    text = Path(path).read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError("missing frontmatter")
    end = text.find("\n---", 4)
    if end == -1:
        raise ValueError("unterminated frontmatter")
    meta = yaml.safe_load(text[4:end])
    if not isinstance(meta, dict):
        raise ValueError("frontmatter must be a mapping")
    return jsonable(meta), text[end + 4 :].lstrip("\n")


def load_document(path) -> dict:
    path = Path(path)
    if path.suffix == ".md":
        return read_markdown(path)[0]
    text = path.read_text(encoding="utf-8")
    data = json.loads(text) if path.suffix == ".json" else jsonable(yaml.safe_load(text))
    if not isinstance(data, dict):
        raise ValueError("document must be a mapping")
    return data


class Registry:
    """Reads schemas/index.json and validates data against named schemas."""

    def __init__(self, root):
        self.root = Path(root)
        self.index = json.loads((self.root / "schemas" / "index.json").read_text(encoding="utf-8"))
        self._cache: dict[str, dict] = {}

    def schema(self, name: str) -> dict:
        if name not in self._cache:
            file = self.index["schemas"][name]
            self._cache[name] = json.loads((self.root / "schemas" / file).read_text(encoding="utf-8"))
        return self._cache[name]

    def validate_data(self, name: str, data) -> list[str]:
        if name not in self.index["schemas"]:
            return [f"unknown schema {name!r}"]
        validator = Draft202012Validator(self.schema(name))
        return sorted(
            f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
            for e in validator.iter_errors(data)
        )

    def rule_for(self, rel: str):
        for rule in self.index["rules"]:
            if fnmatch.fnmatch(rel, rule["glob"]):
                return rule["schema"]
        return None

    def governed_dirs(self) -> set[str]:
        return {r["glob"].split("/")[0] for r in self.index["rules"]}

    def schema_set_sha256(self) -> str:
        import hashlib

        digest = hashlib.sha256()
        for path in sorted((self.root / "schemas").glob("*.json")):
            digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
        return digest.hexdigest()


def _identity_errors(rel: str, path: Path, data: dict) -> list[str]:
    if "id" not in data:
        return []
    expected = path.parent.name if path.name == "skill.md" else path.stem
    if data["id"] == expected:
        return []
    return [f"{rel}: id {data['id']!r} must equal {expected!r}"]


def check_tree(root) -> list[str]:
    """Validate everything. Returns a list of errors; empty means the tree is valid."""
    root = Path(root)
    try:
        reg = Registry(root)
    except Exception as exc:  # noqa: BLE001
        return [f"schemas/index.json: {exc}"]

    errors = [f"schemas/index.json: {e}" for e in reg.validate_data("schema-index", reg.index)]
    if errors:
        return errors

    for name, file in reg.index["schemas"].items():
        path = root / "schemas" / file
        if not path.is_file():
            errors.append(f"schemas/{file}: listed in index but missing")
            continue
        try:
            Draft202012Validator.check_schema(json.loads(path.read_text(encoding="utf-8")))
        except (SchemaError, ValueError) as exc:
            errors.append(f"schemas/{file}: not a valid JSON Schema: {getattr(exc, 'message', exc)}")
    for path in sorted((root / "schemas").glob("*.json")):
        if path.name != "index.json" and path.name not in reg.index["schemas"].values():
            errors.append(f"schemas/{path.name}: not listed in schemas/index.json")
    for rel in REQUIRED_FILES:
        if not (root / rel).is_file():
            errors.append(f"{rel}: required file is missing")
    for rule in reg.index["rules"]:
        if rule["schema"] not in reg.index["schemas"]:
            errors.append(f"schemas/index.json: rule {rule['glob']!r} names unknown schema {rule['schema']!r}")
    if errors:
        return errors

    for folder in sorted(reg.governed_dirs()):
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.name.startswith(".") or path.suffix not in GOVERNED_EXT:
                continue
            rel = path.relative_to(root).as_posix()
            if folder == "schemas" and rel != "schemas/index.json":
                continue
            schema = reg.rule_for(rel)
            if schema is None:
                errors.append(f"{rel}: no schema in schemas/index.json governs this file")
                continue
            try:
                data = load_document(path)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{rel}: unreadable: {exc}")
                continue
            file_errors = reg.validate_data(schema, data)
            errors += [f"{rel}: {e}" for e in file_errors]
            if not file_errors:
                errors += _identity_errors(rel, path, data)

    return errors or _semantic_errors(root, reg)


def _semantic_errors(root: Path, reg: Registry) -> list[str]:
    """Cross-file rules that JSON Schema cannot express. Runs only on a schema-valid tree."""
    errors: list[str] = []
    ceiling = load_document(root / "guardrails" / "limits.yaml")
    playbook_ids = {p.stem for p in (root / "playbooks").glob("*.yaml")}

    for path in sorted((root / "playbooks").glob("*.yaml")):
        pb = load_document(path)
        rel = path.relative_to(root).as_posix()
        ids = [s["id"] for s in pb["steps"]]
        if len(set(ids)) != len(ids):
            errors.append(f"{rel}: duplicate step ids")
        for key, value in pb.get("limits", {}).items():
            if value > ceiling[key]:
                errors.append(f"{rel}: limits.{key}={value} exceeds the guardrail ceiling {ceiling[key]}")
        for i, step in enumerate(pb["steps"]):
            where = f"{rel}: step {step['id']!r}"
            for ref in step.get("input", []):
                if ref not in ids[:i]:
                    errors.append(f"{where}: input {ref!r} must be an earlier step")
            for ref in step.get("may_redirect_to", []):
                if ref not in ids:
                    errors.append(f"{where}: may_redirect_to {ref!r} is not a step")
            skill_dir = root / "skills" / step["skill"]
            if not (skill_dir / "skill.md").is_file() or not (skill_dir / "skill.py").is_file():
                errors.append(f"{where}: skill {step['skill']!r} needs skill.md and skill.py")
            if step["output_schema"] not in reg.index["schemas"]:
                errors.append(f"{where}: output_schema {step['output_schema']!r} is not in schemas/index.json")

    for folder in ("triggers", "evals"):
        for path in sorted((root / folder).glob("*.yaml")):
            data = load_document(path)
            if data["playbook"] not in playbook_ids:
                errors.append(f"{folder}/{path.name}: playbook {data['playbook']!r} does not exist")
    return errors


def require_valid(root) -> None:
    errors = check_tree(root)
    if errors:
        raise ValidationFailure(errors)


def load_playbook(root, playbook_id: str) -> dict:
    return load_document(Path(root) / "playbooks" / f"{playbook_id}.yaml")
