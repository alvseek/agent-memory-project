"""compile-procedures — component inlining and template resolution.

Lives beside the tool it tests. The tool (``setup-scripts/compile-procedures.py``) has a
hyphen in its name, so it is loaded by file path rather than imported as a module.

Behaviour is asserted against **synthetic** repos built in ``tmp_path``: the real
``procedures/`` tree changes constantly, so content-coupled assertions would break for
reasons that have nothing to do with the compiler. The real tree is checked only for the
properties that must hold whatever it contains.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from procedure_composer import FileSource, MemorySource, validate_catalog

ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = ROOT / "setup-scripts" / "compile-procedures.py"

# The installer registers this in the global instructions file, so a reference rooted at it
# resolves at run time. It is what makes leaving a template path in the output safe.
_PLACEHOLDER = "[path-to-agent-memory-project]"

_spec = importlib.util.spec_from_file_location("overlay_compile", _SCRIPT)
cc = importlib.util.module_from_spec(_spec)
sys.modules["overlay_compile"] = cc  # dataclass field resolution needs the module registered
_spec.loader.exec_module(cc)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _mkrepo(
    root: Path,
    procedures: dict[str, str],
    components: dict[str, str] | None = None,
    templates: dict[str, str] | None = None,
    plan_templates: dict[str, str] | None = None,
) -> Path:
    """Build a minimal overlay tree so a behaviour can be asserted in isolation."""
    for name, text in procedures.items():
        _write(root / "procedures" / f"{name}.md", text)
    for name, text in (components or {}).items():
        _write(root / "components" / f"{name}.md", text)
    for name, text in (templates or {}).items():
        _write(root / "templates" / f"{name}.md", text)
    for name, text in (plan_templates or {}).items():
        _write(root / "plan-templates" / f"{name}.md", text)
    return root


def _compile(repo: Path, out: Path) -> list:
    return cc.compile_all(repo, out, verbose=False)


def _first_text(repo: Path, out: Path) -> str:
    """Compiled text of the single procedure in a synthetic repo."""
    return _compile(repo, out)[0].out_path.read_text(encoding="utf-8")


# A component document: header block, `---` rule, then the inlinable body.
_COMPONENT = "# The Component\n\n*Not a standalone skill.*\n\n---\n\nBODY LINE ONE\nBODY LINE TWO\n"


# --------------------------------------------------------------------------- real tree


def test_every_procedure_compiles(tmp_path: Path) -> None:
    reports = cc.compile_all(ROOT, tmp_path, verbose=False)
    sources = {p.stem for p in (ROOT / "procedures").glob("*.md")}
    assert {r.name for r in reports} == sources
    assert sources  # the tree is not empty
    for r in reports:
        assert r.out_path.is_file()


def test_real_tree_has_no_unresolved_references(tmp_path: Path) -> None:
    """The condition `--strict` enforces in CI: every reference resolves."""
    reports = cc.compile_all(ROOT, tmp_path, verbose=False)
    unresolved = {
        r.name: (r.missing_components, r.missing_templates) for r in reports if not r.clean
    }
    assert unresolved == {}


def test_compiled_output_is_self_contained(tmp_path: Path) -> None:
    """An installed command must never *link* to a file the agent cannot reach.

    Components are inlined, so no component link may survive. Template references DO
    survive — the agent copies a template by path, so inlining one would hand over the
    content and take away the source — but only in placeholder-rooted form, which the
    installer registers and the agent can resolve. A bare relative dev-time path could not.

    Asserted as reference forms rather than bare substrings: procedure prose legitimately
    contains example paths like ``src/components/Modal.tsx``, which are not references.
    """
    for report in cc.compile_all(ROOT, tmp_path, verbose=False):
        text = report.out_path.read_text(encoding="utf-8")
        assert not cc._COMPONENT_LINK.search(text), report.name
        for line in text.splitlines():
            for m in cc._TPL_REF.finditer(line):
                assert line[: m.start()].endswith(_PLACEHOLDER), f"{report.name}: {line}"


def test_output_is_lf_only(tmp_path: Path) -> None:
    for report in cc.compile_all(ROOT, tmp_path, verbose=False):
        assert b"\r" not in report.out_path.read_bytes(), report.name


def test_compile_is_deterministic(tmp_path: Path) -> None:
    first = {r.name: r.out_path.read_bytes() for r in _compile(ROOT, tmp_path / "a")}
    second = {r.name: r.out_path.read_bytes() for r in _compile(ROOT, tmp_path / "b")}
    assert first == second


# ---------------------------------------------------------------- component inlining


def test_awakening_delegates_project_discovery_to_git_check(tmp_path: Path) -> None:
    reports = {r.name: r for r in _compile(ROOT, tmp_path)}
    markdown = reports["awaken-coder"].out_path.read_text(encoding="utf-8")
    catalog = validate_catalog(FileSource(ROOT))
    db = catalog.compose("awaken-coder", "db").text

    db_step = (
        "Run `/git-check` passing the current full directory as its argument and pass its "
        "result unchanged as the `projects` argument to `awaken_coder`."
    )
    markdown_step = (
        "Run `/git-check` passing the current full directory as its argument and use its result "
        "unchanged as the project list for the local memory lookup below. This backend does not "
        "invoke `awaken_coder`."
    )
    assert db_step in db and db_step not in markdown
    assert markdown_step in markdown and markdown_step not in db
    for text in (db, markdown):
        assert "Traverse submodules recursively" not in text
        assert "git ls-files --stage" not in text
        assert "git remote get-url origin" not in text
        assert "If this agent has no episode for the home project, say so" in text
        assert "don’t present another project’s or agent’s episode as the home project’s" in text
        assert "If `.agents/session/` exists" in text
        assert "awaken-coder-local" not in text
    assert "git remote get-url origin" in catalog.compose("set-project-task-workflow", "db").text


def test_awakening_task_hook_contract_is_project_owned(tmp_path: Path) -> None:
    report = next(r for r in _compile(ROOT, tmp_path) if r.name == "awaken-coder")
    text = report.out_path.read_text(encoding="utf-8")
    task_step = text.split("**Task workflow.**", 1)[1].split(
        "**Report the coding awakening.**", 1
    )[0]

    assert "home project’s shared context" in task_step
    assert "no entry, skip silently" in task_step
    assert "report the ambiguity and skip" in task_step
    assert "Follow only the entry’s **Awakening Hook**" in task_step
    assert "connection, scope, and filters" in task_step
    assert "don’t create or change tasks or the workflow" in task_step
    assert "A skipped check is not a zero-task result" in task_step
    for forbidden in ("Todoist", "Jira", "Linear", "aquazone", "invintiry", "ocx-", "plko"):
        assert forbidden not in task_step


def test_task_workflow_storage_reads_match_each_backend() -> None:
    catalog = validate_catalog(FileSource(ROOT))
    hooks = {}
    for backend in ("markdown", "db"):
        text = catalog.compose("awaken-coder", backend).text
        hook = text.split("**Task workflow.**", 1)[1].split("Follow only the entry’s", 1)[0]
        local_hint = text.index("If `.agents/session/` exists")
        assert local_hint < text.index("### Identify the project set")
        assert "/load-local-context" not in text
        assert ("HOME = { MAP_PATH" in text) == (backend == "markdown")
        assert ("CONTEXT_DIR/task-workflow.md" in hook) == (backend == "markdown")
        assert "single match" in hook
        hooks[backend] = hook

    for constraint in (
        "`project` is `projects[0]`",
        "`scope` is `shared`",
        "`theme` is exactly `task-workflow`",
        "get_memory(uuid)",
    ):
        assert constraint in hooks["db"]


def test_awakening_loads_at_most_two_episode_bodies_on_each_backend() -> None:
    catalog = validate_catalog(FileSource(ROOT))
    selection = {
        "markdown": "the newest episode of any project in the set when that is a different file",
        "db": "the newest episode of the whole project set when that is a different episode",
    }
    for backend, rule in selection.items():
        text = catalog.compose("awaken-coder", backend).text
        assert rule in text, backend
        assert "when that is a different episode" in text.split("**Carry-forward:**", 1)[1]
        assert "the newest indexed episode for each project" not in text
        assert "one per project" not in text
        assert "Read only the newest matching body for each project" not in text


def test_task_workflow_authoring_compiles_with_identity_and_home(tmp_path: Path) -> None:
    report = next(r for r in _compile(ROOT, tmp_path) if r.name == "set-project-task-workflow")
    text = report.out_path.read_text(encoding="utf-8")

    assert report.clean
    assert report.components == ["project-identity", "home-contract"]
    assert "$ARGUMENTS" in text
    assert "git remote get-url origin" in text
    assert "HOME = { MAP_PATH, CONTEXT_DIR, SESSION_DIR, KNOWLEDGE_DIR }" in text
    assert "/components/" not in text
    assert "Only the current project is a write target" in text
    assert "**shared scope**, theme **`task-workflow`**" in text
    assert "Preserve an existing local-memory override" in text
    assert "Multiple matches: report the ambiguity" in text
    assert "cannot be read is a load failure" in text
    assert 'read_procedure("update-project-context")' in text
    assert "Start at Step 3 of `/update-project-context`" in text
    assert "Do not restart its project/scope selection" in text
    assert "Re-list before creating" in text
    assert "Read back the saved entry and its shared index row" in text


def test_task_workflow_authoring_keeps_incomplete_setup_read_only(tmp_path: Path) -> None:
    reports = {r.name: r for r in _compile(ROOT, tmp_path)}
    authoring = reports["set-project-task-workflow"].out_path.read_text(encoding="utf-8")
    awakening = reports["awaken-coder"].out_path.read_text(encoding="utf-8")

    for required in (
        "Do not install integrations, initiate login or OAuth setup",
        "Never create, assign, comment on, complete or transition tasks as a probe",
        "smallest read-only check",
        "account, project scope and query",
        "Cover pagination when reporting a total",
        "allow an **Incomplete** draft",
        "explicitly `Not validated`",
        "if readiness is `Incomplete`, report the missing setup and skip task queries",
        "Wait for explicit approval before saving",
        "preserve unrelated workflow content",
        "Do not run awakening or modify actual tasks",
    ):
        assert required in authoring
    assert "`Readiness: Incomplete`" in awakening
    assert "report the missing setup without querying tasks" in awakening


def test_component_is_inlined_at_its_reference_point(tmp_path: Path) -> None:
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": "Intro.\n\nDo [The Thing](x/components/comp-one.md) now.\n\nOutro.\n"},
        components={"comp-one": _COMPONENT},
    )
    reports = _compile(repo, tmp_path / "out")
    text = reports[0].out_path.read_text(encoding="utf-8")

    assert "Do The Thing now." in text  # link replaced by its label
    assert "BODY LINE ONE" in text  # body inserted
    ref, body, outro = text.index("Do The Thing"), text.index("BODY LINE ONE"), text.index("Outro.")
    assert ref < body < outro  # inserted at the reference point, not appended
    assert "*Not a standalone skill.*" not in text  # header above the `---` rule is dropped
    assert reports[0].components == ["comp-one"]


def test_other_links_on_the_line_survive(tmp_path: Path) -> None:
    """Only component links are de-linked.

    Regression: the original shell compiler ran a global de-link over any line holding a
    component reference, which silently flattened a real in-doc anchor into plain text.
    """
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": "Use [Comp](x/components/comp-one.md) and see [Docs](#docs) below.\n"},
        components={"comp-one": _COMPONENT},
    )
    assert "Use Comp and see [Docs](#docs) below." in _first_text(repo, tmp_path / "out")


def test_prose_mention_of_a_component_path_is_not_a_reference(tmp_path: Path) -> None:
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": "Components live in components/comp-one.md on disk.\n"},
        components={"comp-one": _COMPONENT},
    )
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    assert report.components == []
    assert "BODY LINE ONE" not in report.out_path.read_text(encoding="utf-8")


def test_missing_component_is_reported_not_silent(tmp_path: Path) -> None:
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": "Follow the [Gone](x/components/nope.md).\n"},
        components={},
    )
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    assert report.missing_components == ["nope"]
    assert not report.clean  # this is what `--strict` fails CI on


# ----------------------------------------------------------------------- templates


def test_templates_are_resolved_but_never_inlined(tmp_path: Path) -> None:
    """Discovery still walks templates transitively; nothing is copied into the output.

    A template is an artifact the procedure *copies to disk*, so the agent needs its path.
    Inlining one hands over the content and takes away the source — which is exactly how
    ``cp {source} ...`` ended up with nothing to substitute.
    """
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": "Shape it per [the plan](x/plan-templates/outer-template.md).\n"},
        plan_templates={
            "outer-template": "# Outer\n\nOUTER BODY, see [inner](y/templates/inner-template.md).\n"
        },
        templates={"inner-template": "# Inner\n\nINNER BODY\n"},
    )
    report = _compile(repo, tmp_path / "out")[0]
    text = report.out_path.read_text(encoding="utf-8")

    assert report.templates == ["outer-template", "inner-template"]  # discovery order, transitive
    assert "Shape it per [the plan](x/plan-templates/outer-template.md)." in text  # untouched
    assert "## Templates" not in text  # the appendix is gone
    assert "OUTER BODY" not in text and "INNER BODY" not in text  # no body reaches the output


def test_backtick_code_path_template_reference_is_left_alone(tmp_path: Path) -> None:
    ref = "`[path-to-agent-memory-project]/templates/tpl-one.md`"
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": f"See {ref} here.\n"},
        templates={"tpl-one": "# T1\n\nT1 BODY\n"},
    )
    assert f"See {ref} here." in _first_text(repo, tmp_path / "out")


def test_anchored_template_reference_keeps_its_path_and_anchor(tmp_path: Path) -> None:
    ref = "x/templates/tpl-one.md#some-section"
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": f"Jump to [a section]({ref}).\n"},
        templates={"tpl-one": "# T1\n\nT1 BODY\n"},
    )
    assert f"Jump to [a section]({ref})." in _first_text(repo, tmp_path / "out")


def test_missing_template_is_reported(tmp_path: Path) -> None:
    """A dangling template path is the one failure this stage still exists to catch."""
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": "Per [gone](x/templates/gone.md).\n"},
        templates={},
    )
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    assert report.missing_templates == ["gone"]
    assert not report.clean  # this is what `--strict` fails CI on


def test_procedure_with_no_references_is_copied_verbatim(tmp_path: Path) -> None:
    repo = _mkrepo(tmp_path / "repo", procedures={"p": "Nothing to inline here.\n"})
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    assert report.templates == []
    assert report.out_path.read_text(encoding="utf-8") == "Nothing to inline here.\n"


# ----------------------------------------------------------------------------- CLI


def test_strict_passes_on_the_real_tree(tmp_path: Path) -> None:
    assert cc.main(["--strict", "--quiet", "--out", str(tmp_path)]) == 0


@pytest.mark.parametrize("prefix", ["\n", "  ", "\ufeff"])
def test_misplaced_format2_opener_fails_even_without_strict(tmp_path, monkeypatch, capsys, prefix):
    source = (ROOT / "procedures/awaken-coder.md").read_text(encoding="utf-8")
    repo = _mkrepo(tmp_path / "repo", procedures={"awaken-coder": prefix + source})
    monkeypatch.setattr(cc, "_ROOT", repo)
    out = tmp_path / "out"
    for options in ([], ["--strict"]):
        assert cc.main([*options, "--quiet", "--out", str(out)]) == 1
        assert "awaken-coder.md: the +++ metadata opener must be alone on line 1" in (
            capsys.readouterr().err
        )
        assert not (out / "awaken-coder.md").exists()


@pytest.mark.parametrize(
    "legacy",
    [
        "+++ marks the start of metadata.\n\nMention `@start storage` in prose.\n",
        '```toml\n+++\nformat_version = 2\n+++\n```\n',
        '~~~markdown\n@start component id="sample" ref="example.md"\n@end component\n~~~\n',
        "> +++\n> format_version = 2\n> +++\n> @start storage\n",
        "    +++\n    format_version = 2\n    +++\n    @start storage\n",
    ],
)
def test_legacy_prose_and_literal_format2_examples_still_compile(tmp_path, legacy):
    repo = _mkrepo(tmp_path / "repo", procedures={"p": legacy})
    report = _compile(repo, tmp_path / "out")[0]
    assert report.clean
    assert report.out_path.read_bytes() == legacy.encode("utf-8")


# ------------------------------------------------------------------ storage seam

_BACKEND = "# Backend\n\n## p\n\n### § do-thing\n\nECHO DO THING\n"
_SEAMED = "Intro.\n\nDo the thing (**§ do-thing**).\n\n## Storage Mechanics\n\nSee backends.\n"


def test_seam_marker_is_swapped_for_backend_ops(tmp_path: Path) -> None:
    repo = _mkrepo(tmp_path / "repo", procedures={"p": _SEAMED})
    _write(repo / "storage-backends" / "markdown.md", _BACKEND)
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    text = report.out_path.read_text(encoding="utf-8")

    assert "## Storage Mechanics" not in text  # marker header dropped
    assert "ECHO DO THING" in text  # backend op inlined
    assert "§ do-thing" in text  # sigil kept as provenance
    assert report.referenced_ops == ["do-thing"]
    assert report.unresolved_ops == []
    assert report.clean


def test_seam_unresolved_op_is_reported(tmp_path: Path) -> None:
    repo = _mkrepo(
        tmp_path / "repo",
        procedures={"p": "Do it (**§ missing-op**).\n\n## Storage Mechanics\n\nx\n"},
    )
    _write(repo / "storage-backends" / "markdown.md", _BACKEND)  # defines only § do-thing
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    assert report.unresolved_ops == ["missing-op"]
    assert not report.clean  # this is what `--strict` fails CI on


def test_seam_without_a_backend_section_is_reported(tmp_path: Path) -> None:
    repo = _mkrepo(tmp_path / "repo", procedures={"p": _SEAMED})
    _write(repo / "storage-backends" / "markdown.md", "# Backend\n\n## other\n\n### § other\n\nx\n")
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    assert report.missing_backend
    assert not report.clean


def test_procedure_without_a_seam_gains_no_ops(tmp_path: Path) -> None:
    repo = _mkrepo(tmp_path / "repo", procedures={"p": "Just prose.\n"})
    report = cc.compile_all(repo, tmp_path / "out", verbose=False)[0]
    assert report.referenced_ops == []
    assert report.out_path.read_text(encoding="utf-8") == "Just prose.\n"


def test_no_seam_marker_reaches_the_real_output(tmp_path: Path) -> None:
    for report in cc.compile_all(ROOT, tmp_path, verbose=False):
        assert not cc._seam.has_seam(report.out_path.read_text(encoding="utf-8")), report.name


def test_every_storage_op_resolves_on_the_real_tree(tmp_path: Path) -> None:
    for report in cc.compile_all(ROOT, tmp_path, verbose=False):
        assert report.unresolved_ops == [], report.name
        assert not report.missing_backend, report.name


def test_db_regions_define_every_referenced_op() -> None:
    catalog = validate_catalog(FileSource(ROOT))
    for name in catalog.procedures:
        _, unresolved = cc.storage_ops(catalog.compose(name, "db"))
        assert not unresolved, f"{name}: unresolved DB storage ops: {unresolved}"


def test_db_op_must_be_defined_in_a_selected_region() -> None:
    source = FileSource(ROOT)
    files = {path: source.read(path) for path in source.paths("procedures")}
    db_path = "procedures/memory/storage-backends/db.md"
    marker = b'@start region id="load-project-context"\n'
    before, region, remaining = files[db_path].partition(marker)
    body, closing, after = remaining.partition(b"@end region")
    heading = "### § list-context-entries\n".encode()
    assert heading in body
    # Leave a definition in another procedure's region, outside the selected one.
    other = b'@start region id="find-project-context-entry"\n'
    assert other in before
    before = before.replace(other, other + heading, 1)
    files[db_path] = before + region + body.replace(heading, b"", 1) + closing + after

    catalog = validate_catalog(MemorySource(files))
    assert cc.storage_ops(catalog.compose("load-project-context", "db"))[1] == [
        "list-context-entries"
    ]
    assert cc.storage_ops(catalog.compose("pull-project", "db")) == ([], [])
