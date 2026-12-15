"""Format 2 sources use the shared composer and retain backend-specific mechanics."""

from pathlib import Path

import pytest
from procedure_composer import CompositionError, FileSource, MemorySource, compose, validate_catalog

ROOT = Path(__file__).resolve().parents[1]


def test_real_catalog_renders_both_backends_and_tool_instructions() -> None:
    source = FileSource(ROOT)
    catalog = validate_catalog(source)
    assert set(catalog.procedures) == {p.stem for p in (ROOT / "procedures").glob("*.md")}
    for name in catalog.procedures:
        for backend in ("markdown", "db"):
            result = catalog.compose(name, backend)
            assert result.text
    db = catalog.compose("update-project-context", "db").text
    markdown = catalog.compose("update-project-context", "markdown").text
    assert "create_shared_context_entry(project" in db
    assert "create_agent_context_entry(project" in db
    assert "create_shared_context_entry(project" not in markdown
    assert 'read_resource("project-context-template")' in db
    path = "[path-to-agent-memory-project]/templates/project-context-template.md"
    assert path in markdown and path not in db


def test_coding_awakening_uses_fresh_core_and_project_history() -> None:
    source = FileSource(ROOT)
    db = compose("awaken-coder", "db", source).text
    markdown = compose("awaken-coder", "markdown", source).text
    for text in (db, markdown):
        assert "awaken-agent <domain> --fresh" in text
    call = 'awaken_coder(domain, projects, reasoning="index")'
    assert call in db and 'awaken(domain, mode="fresh", reasoning="index")' in db
    assert "`awaken(domain)`" not in db
    assert "with `--bodies`, leave `reasoning` out of both" in db
    assert "awaken_coder(" not in markdown
    assert "Neither `--bodies` nor `--index` changes anything on this backend" in markdown
    assert "# Recent Context Episodes" in markdown
    assert "pass its result unchanged as the `projects` argument to `awaken_coder`" in db
    assert (
        "use its result unchanged as the project list for the local memory lookup below"
        in markdown
    )
    assert "This backend does not invoke `awaken_coder`" in markdown
    for text in (db, markdown):
        assert "Traverse submodules recursively" not in text
        assert "git ls-files --stage" not in text


@pytest.mark.parametrize("backend", ["markdown", "db"])
def test_memory_checkpoint_can_be_called_without_wrap_up(backend: str) -> None:
    source = FileSource(ROOT)
    checkpoint = compose("update-project-memory", backend, source).text
    wrap_up = compose("project-wrap-up", backend, source).text
    assert checkpoint.index("`/update-project-context`") < checkpoint.index("`/update-memory`")
    assert "git remote get-url origin" in checkpoint
    assert "/push-" not in checkpoint
    assert "/map-orientation" not in checkpoint
    assert wrap_up.index("`/push-project <mode>`") < wrap_up.index("`/update-project-memory`")
    assert "`/update-project-context`" not in wrap_up
    assert "`/update-memory`" not in wrap_up


def test_unknown_component_and_storage_region_fail() -> None:
    source = FileSource(ROOT)
    files = {path: source.read(path) for path in source.paths("procedures")}

    altered = dict(files)
    path = "procedures/awaken-coder.md"
    old = b'target="load-context-indexes"'
    assert old in altered[path]
    altered[path] = altered[path].replace(old, b'target="missing-region"', 1)
    with pytest.raises(CompositionError, match="missing"):
        compose("awaken-coder", "db", MemorySource(altered))

    altered = dict(files)
    component_path = "procedures/set-project-task-workflow.md"
    old = b"procedures/components/project-identity.md"
    assert old in altered[component_path]
    altered[component_path] = altered[component_path].replace(
        old, b"procedures/components/missing.md", 1
    )
    with pytest.raises(CompositionError, match="missing"):
        compose("set-project-task-workflow", "db", MemorySource(altered))
