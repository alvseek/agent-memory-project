"""git-check discovery against disposable real Git repositories.

Covers the project identity rules, recursive gitlink traversal (checked-out and
uninitialized children), stable deduplication by path before name, and the failure
shape: per-path errors on stderr, nothing on stdout, non-zero exit. No exclusions are
applied: the push-exclude policy belongs to pushing, not discovery.
"""

from __future__ import annotations

import json
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = ROOT / "templates" / "git-check.md"

_loader = SourceFileLoader("overlay_git_check", str(_SCRIPT))
_spec = spec_from_loader(_loader.name, _loader)
gc = module_from_spec(_spec)
sys.modules["overlay_git_check"] = gc
_loader.exec_module(gc)

_GIT_FLAGS = [
    "-c", "user.name=Tester",
    "-c", "user.email=tester@example.com",
    "-c", "core.autocrlf=false",
    "-c", "protocol.file.allow=always",
]


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *_GIT_FLAGS, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"git {args} failed in {cwd}: {result.stderr}")
    return result.stdout.strip()


def _repo(path: Path, name: str = "repo.md") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    (path / name).write_text("seed\n", encoding="utf-8")
    _git(path, "add", name)
    _git(path, "commit", "-q", "-m", "seed")
    return path


def _head(path: Path) -> str:
    return _git(path, "rev-parse", "HEAD")


def _write_gitmodules(path: Path, entries: list[tuple[str, str, str]]) -> None:
    lines = []
    for name, subpath, url in entries:
        lines.extend(
            [
                f'[submodule "{name}"]',
                f"\tpath = {subpath}",
                f"\turl = {url}",
            ]
        )
    (path / ".gitmodules").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _add_gitlink(parent: Path, subpath: str, commit: str) -> None:
    _git(parent, "update-index", "--add", "--cacheinfo", f"160000,{commit},{subpath}")


def _commit_all(repo: Path, message: str = "add submodules") -> None:
    if (repo / ".gitmodules").exists():
        _git(repo, "add", ".gitmodules")
    _git(repo, "commit", "-q", "-m", message)


def _cli(directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), str(directory)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _discover(directory: Path) -> list[str]:
    result = _cli(directory)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()
    return json.loads(result.stdout)


def test_non_git_directory_returns_selected_folder_name(tmp_path: Path) -> None:
    selected = tmp_path / "plain folder"
    selected.mkdir()
    assert _discover(selected) == ["plain folder"]
    assert _discover(selected / ".." / selected.name) == ["plain folder"]


def test_inside_git_uses_origin_name_and_falls_back_to_root_folder(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "root-folder")
    nested = repo / "a" / "nested dir"
    nested.mkdir(parents=True)
    assert _discover(nested) == ["root-folder"]

    _git(repo, "remote", "add", "origin", "https://github.com/alvseek/asgard-deploy.git")
    assert _discover(nested) == ["asgard-deploy"]

    _git(repo, "remote", "set-url", "origin", "git@github.com:alvseek/hermod-deploy.git")
    assert _discover(repo) == ["hermod-deploy"]


def test_checkout_folder_is_named_from_submodule_url_not_folder_name(tmp_path: Path) -> None:
    parent = _repo(tmp_path / "root")
    _git(parent, "remote", "add", "origin", "https://github.com/alvseek/root.git")
    child = _repo(parent / "control-files")
    _write_gitmodules(
        parent,
        [("control", "control-files", "https://github.com/alvseek/agent-memory-system.git")],
    )
    _add_gitlink(parent, "control-files", _head(child))
    _commit_all(parent)

    assert _discover(parent) == ["root", "agent-memory-system"]


def test_relative_and_ssh_submodule_urls_resolve_and_recurse(tmp_path: Path) -> None:
    parent = _repo(tmp_path / "hermod-deploy")
    _git(parent, "remote", "add", "origin", "https://github.com/alvseek/hermod-deploy.git")
    child = _repo(parent / "hermod-server")
    grandchild = _repo(child / "agent-memory-project")
    _write_gitmodules(
        child,
        [("project", "agent-memory-project", "../agent-memory-project")],
    )
    _add_gitlink(child, "agent-memory-project", _head(grandchild))
    _commit_all(child, "child with grandchild")
    _write_gitmodules(
        parent,
        [("server", "hermod-server", "git@github.com:alvseek/hermod-server.git")],
    )
    _add_gitlink(parent, "hermod-server", _head(child))
    _commit_all(parent)

    nested = parent / "some nested dir"
    nested.mkdir()
    assert _discover(nested) == [
        "hermod-deploy",
        "hermod-server",
        "agent-memory-project",
    ]
    assert _discover(parent / "hermod-server") == [
        "hermod-server",
        "agent-memory-project",
    ]


def test_distinct_checkout_paths_are_traversed_before_names_are_deduplicated(
    tmp_path: Path,
) -> None:
    parent = _repo(tmp_path / "root")
    left_shared = _repo(parent / "left" / "shared")
    right_shared = _repo(parent / "right" / "shared")
    left_kid = _repo(left_shared / "kid")
    right_kid = _repo(right_shared / "kid")
    _write_gitmodules(left_shared, [("kid", "kid", "../left-kid")])
    _add_gitlink(left_shared, "kid", _head(left_kid))
    _commit_all(left_shared)
    _write_gitmodules(right_shared, [("kid", "kid", "../right-kid")])
    _add_gitlink(right_shared, "kid", _head(right_kid))
    _commit_all(right_shared)
    _write_gitmodules(
        parent,
        [
            ("left-shared", "left/shared", "https://github.com/alvseek/shared.git"),
            ("right-shared", "right/shared", "https://github.com/alvseek/shared.git"),
        ],
    )
    _add_gitlink(parent, "left/shared", _head(left_shared))
    _add_gitlink(parent, "right/shared", _head(right_shared))
    _commit_all(parent)

    assert _discover(parent) == ["root", "shared", "left-kid", "right-kid"]


def test_no_directory_name_exclusion_is_applied(tmp_path: Path) -> None:
    parent = _repo(tmp_path / "root")
    child = _repo(parent / "vendor" / "lib")
    _write_gitmodules(
        parent,
        [("lib", "vendor/lib", "https://github.com/alvseek/vendor-lib.git")],
    )
    _add_gitlink(parent, "vendor/lib", _head(child))
    _commit_all(parent)

    assert _discover(parent) == ["root", "vendor-lib"]


def test_uninitialized_child_is_inspected_from_local_git_objects_without_initializing(
    tmp_path: Path,
) -> None:
    source = _repo(tmp_path / "source-child")
    grandchild_source = _repo(tmp_path / "source-grandchild")
    _write_gitmodules(source, [("grand", "grand", "https://github.com/alvseek/grand-child.git")])
    _add_gitlink(source, "grand", _head(grandchild_source))
    _commit_all(source, "add grandchild")

    parent = _repo(tmp_path / "root")
    _git(parent, "remote", "add", "origin", "https://github.com/alvseek/root.git")
    _git(parent, "submodule", "add", "--name", "child", str(source), "child")
    _git(
        parent,
        "config",
        "-f",
        ".gitmodules",
        "submodule.child.url",
        "https://github.com/alvseek/child.git",
    )
    _commit_all(parent, "add child")
    child_commit = _git(parent, "ls-files", "--stage", "--", "child").split()[1]
    nested_gitdir = parent / ".git" / "modules" / "child" / "modules" / "grand"
    nested_gitdir.parent.mkdir(parents=True, exist_ok=True)
    _git(parent, "clone", "--bare", "-q", str(grandchild_source), str(nested_gitdir))

    _git(parent, "submodule", "deinit", "-f", "child")
    assert not (parent / "child" / ".git").exists()
    assert _git(parent, "ls-files", "--stage", "--", "child").split()[1] == child_commit

    result = _discover(parent)
    assert result == ["root", "child", "grand-child"]
    assert not (parent / "child").exists() or not (parent / "child" / ".git").exists(), (
        "discovery must not initialize the child checkout"
    )


def test_missing_checkout_without_local_object_fails_with_affected_path(tmp_path: Path) -> None:
    parent = _repo(tmp_path / "root")
    _write_gitmodules(
        parent,
        [("child", "child", "https://github.com/alvseek/child.git")],
    )
    _add_gitlink(parent, "child", "a" * 40)
    _commit_all(parent)

    result = _cli(parent)
    assert result.returncode != 0
    assert result.stdout == ""
    assert str(parent / "child") in result.stderr
    assert "not available in local Git objects" in result.stderr


def test_missing_mapping_is_reported_per_path_and_returns_no_partial_array(tmp_path: Path) -> None:
    parent = _repo(tmp_path / "root")
    present = _repo(parent / "present")
    _write_gitmodules(
        parent,
        [("present", "present", "https://github.com/alvseek/present.git")],
    )
    _add_gitlink(parent, "present", _head(present))
    _add_gitlink(parent, "orphan", "b" * 40)
    _commit_all(parent)

    result = _cli(parent)
    assert result.returncode != 0
    assert result.stdout == ""
    assert str(parent / "orphan") in result.stderr
    assert "no .gitmodules URL mapping" in result.stderr


def test_missing_gitmodules_file_is_an_error_when_gitlinks_exist(tmp_path: Path) -> None:
    parent = _repo(tmp_path / "root")
    _add_gitlink(parent, "child", "c" * 40)
    _commit_all(parent)

    result = _cli(parent)
    assert result.returncode != 0
    assert result.stdout == ""
    assert str(parent / "child") in result.stderr


def test_absent_selected_directory_fails(tmp_path: Path) -> None:
    result = _cli(tmp_path / "does-not-exist")
    assert result.returncode != 0
    assert result.stdout == ""
    assert "does-not-exist" in result.stderr


def test_discover_projects_reusable_api(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "api repo")
    _git(repo, "remote", "add", "origin", "https://github.com/alvseek/api-repo.git")
    assert gc.discover_projects(repo) == ["api-repo"]
    with pytest.raises(gc.DiscoveryError):
        gc.discover_projects(tmp_path / "missing")
