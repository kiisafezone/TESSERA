from orchestrator import validate


def test_example_tree_is_valid():
    from conftest import REPO

    assert validate.check_tree(REPO) == []


def test_unknown_key_in_playbook_step_is_refused(project):
    path = project / "playbooks" / "research-report.yaml"
    path.write_text(path.read_text().replace("    skill: writer", "    skill: writer\n    when: draft.ok"))
    errors = validate.check_tree(project)
    assert any("when" in e for e in errors)


def test_file_without_a_schema_is_refused(project):
    (project / "kb" / "stray.yaml").write_text("id: stray\n")
    assert any("no schema" in e for e in validate.check_tree(project))


def test_markdown_without_frontmatter_is_refused(project):
    (project / "kb" / "plain.md").write_text("just text\n")
    assert any("plain.md" in e and "frontmatter" in e for e in validate.check_tree(project))


def test_kb_requires_source_and_date(project):
    (project / "kb" / "bare.md").write_text("---\nid: bare\n---\n- fact\n")
    errors = validate.check_tree(project)
    assert any("bare.md" in e and "source" in e for e in errors)


def test_id_must_match_file_name(project):
    (project / "kb" / "other.md").write_text("---\nid: nope\nsource: x\ndate: 2026-01-01\n---\n- a\n")
    assert any("must equal" in e for e in validate.check_tree(project))


def test_playbook_cannot_raise_the_ceiling(project):
    path = project / "playbooks" / "research-report.yaml"
    path.write_text(path.read_text().replace("max_steps: 12", "max_steps: 999"))
    assert any("exceeds the guardrail ceiling" in e for e in validate.check_tree(project))


def test_redirect_target_must_be_a_step(project):
    path = project / "playbooks" / "research-report.yaml"
    path.write_text(path.read_text().replace("may_redirect_to: [draft]", "may_redirect_to: [ghost]"))
    assert any("ghost" in e for e in validate.check_tree(project))


def test_invalid_schema_file_is_refused(project):
    (project / "schemas" / "draft.json").write_text('{"type": "not-a-type"}')
    assert any("not a valid JSON Schema" in e for e in validate.check_tree(project))


# ---------- Batch 2, H1.5: the named tests the restored suite was missing ----------


def test_playbook_input_must_be_earlier_step(project):
    path = project / "playbooks" / "research-report.yaml"
    path.write_text(path.read_text().replace("input: [research]", "input: [review]"))
    assert any("must be an earlier step" in e for e in validate.check_tree(project))


def test_skill_missing_py_is_error(project):
    (project / "skills" / "writer" / "skill.py").unlink()
    assert any("skill 'writer' needs skill.md and skill.py" in e for e in validate.check_tree(project))


def test_schema_set_hash_changes_when_schema_changes(project):
    from orchestrator.validate import Registry

    before = Registry(project).schema_set_sha256()
    (project / "schemas" / "draft.json").write_text('{"type": "object"}')
    after = Registry(project).schema_set_sha256()
    assert before != after
