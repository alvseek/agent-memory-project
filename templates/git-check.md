#!/usr/bin/env python3
# Git Check

"""Discover the home-first repository list for a coding awakening, read-only.

The selected directory is inspected through Git only: the repository name comes from the
root origin URL (falling back to the root folder), recorded gitlinks are matched to their
``.gitmodules`` URLs, and child repositories are traversed recursively before names are
deduplicated in stable order. A child whose checkout is absent is inspected from locally
available Git objects; discovery never initializes or fetches a submodule.

Successful output is a single nonempty JSON array of repository names on stdout. Any
missing mapping or inaccessible child tree is reported per affected path on stderr, the
process exits non-zero, and nothing is printed on stdout.
"""

from __future__ import annotations

VERSION = "2026-12-15"

import json
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

_SCP_LIKE = re.compile(r"^([^/\\\s]+@[^:/\s]+):(.*)$")
_CONFIG_KEY = re.compile(r"^submodule\.(.+)\.(path|url)$")
_GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}


class DiscoveryError(Exception):
    """Discovery failed; ``problems`` holds one path-prefixed line per affected path."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="surrogateescape")


def _git(
    args: list[str],
    *,
    cwd: Path | None = None,
    git_dir: Path | None = None,
) -> subprocess.CompletedProcess[bytes]:
    command = ["git"]
    if git_dir is not None:
        command.append(f"--git-dir={git_dir}")
    if cwd is not None:
        command.extend(["-C", str(cwd)])
    command.extend(args)
    return subprocess.run(
        command,
        capture_output=True,
        check=False,
        env=_GIT_ENV,
    )


def _split_url(url: str) -> tuple[str, str]:
    """Split a remote URL into ``(prefix, path)`` without assuming a URL form."""
    url = url.strip()
    if "://" in url:
        parsed = urlsplit(url)
        return f"{parsed.scheme}://{parsed.netloc}", parsed.path
    match = _SCP_LIKE.match(url)
    if match:
        return f"{match.group(1)}:", "/" + match.group(2).lstrip("/")
    return "", url.replace("\\", "/")


def resolve_submodule_url(parent_url: str | None, child_url: str) -> str:
    """Resolve a ``./`` or ``../`` submodule URL against its superproject remote URL."""
    if not child_url.startswith(("./", "../")):
        return child_url
    if not parent_url:
        return child_url
    prefix, parent_path = _split_url(parent_url)
    if not parent_path.startswith("/"):
        parent_path = "/" + parent_path
    resolved = posixpath.normpath(f"{parent_path.rstrip('/')}/{child_url}")
    if not resolved.startswith("/"):
        resolved = "/" + resolved
    return prefix + resolved


def repo_name_from_url(url: str) -> str:
    """The repository name a Git URL refers to: its last non-empty path component."""
    _prefix, path = _split_url(url)
    cleaned = path.rstrip("/\\")
    name = cleaned.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if name.endswith(".git"):
        name = name[:-4]
    return name


def _origin_url(repo_path: Path, git_dir: Path | None = None) -> str | None:
    result = _git(
        ["remote", "get-url", "origin"],
        cwd=repo_path if git_dir is None else None,
        git_dir=git_dir,
    )
    if result.returncode != 0:
        return None
    value = _decode(result.stdout).strip()
    return value or None


def _gitlinks_from_index(repo_path: Path) -> list[tuple[str, str]]:
    result = _git(["ls-files", "--stage", "-z"], cwd=repo_path)
    if result.returncode != 0:
        raise OSError(_decode(result.stderr).strip() or "git ls-files failed")
    links: list[tuple[str, str]] = []
    for entry in result.stdout.split(b"\0"):
        if not entry:
            continue
        meta, separator, path = entry.partition(b"\t")
        if not separator:
            continue
        fields = meta.split()
        if len(fields) >= 3 and fields[0] == b"160000":
            links.append((_decode(path), fields[1].decode("ascii")))
    return sorted(links, key=lambda item: item[0])


def _gitlinks_from_tree(git_dir: Path, commit: str) -> list[tuple[str, str]]:
    result = _git(
        ["ls-tree", "-r", "-z", "--full-tree", commit],
        git_dir=git_dir,
    )
    if result.returncode != 0:
        raise OSError(_decode(result.stderr).strip() or "git ls-tree failed")
    links: list[tuple[str, str]] = []
    for entry in result.stdout.split(b"\0"):
        if not entry:
            continue
        meta, separator, path = entry.partition(b"\t")
        if not separator:
            continue
        fields = meta.split()
        if len(fields) >= 3 and fields[0] == b"160000":
            links.append((_decode(path), fields[2].decode("ascii")))
    return sorted(links, key=lambda item: item[0])


def _parse_gitmodules(raw: bytes) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        key_bytes, separator, value_bytes = entry.partition(b"\n")
        if not separator:
            continue
        key = _decode(key_bytes)
        match = _CONFIG_KEY.match(key)
        if not match:
            continue
        section, field = match.groups()
        sections.setdefault(section, {})[field] = _decode(value_bytes)
    return sections


def _gitmodules_from_file(repo_path: Path) -> dict[str, dict[str, str]] | None:
    path = repo_path / ".gitmodules"
    if not path.is_file():
        return None
    result = _git(["config", "--file", str(path), "--list", "-z"])
    if result.returncode != 0:
        raise OSError(_decode(result.stderr).strip() or ".gitmodules could not be parsed")
    return _parse_gitmodules(result.stdout)


def _gitmodules_from_tree(git_dir: Path, commit: str) -> dict[str, dict[str, str]] | None:
    result = _git(
        ["config", f"--blob={commit}:.gitmodules", "--list", "-z"],
        git_dir=git_dir,
    )
    if result.returncode != 0:
        return None
    return _parse_gitmodules(result.stdout)


def _commit_available(git_dir: Path, commit: str) -> bool:
    result = _git(["cat-file", "-e", f"{commit}^{{commit}}"], git_dir=git_dir)
    return result.returncode == 0


def _absolute_git_dir(repo_path: Path) -> Path:
    result = _git(["rev-parse", "--absolute-git-dir"], cwd=repo_path)
    if result.returncode != 0:
        raise OSError(_decode(result.stderr).strip() or "git dir unavailable")
    return Path(_decode(result.stdout).strip())


def discover_projects(directory: str | Path) -> list[str]:
    """Return the home-first project list for ``directory`` or raise ``DiscoveryError``."""
    selected = Path(os.path.abspath(str(directory)))
    if not selected.is_dir():
        raise DiscoveryError(
            [f"{selected}: selected directory does not exist or is not a directory"]
        )

    probe = _git(["rev-parse", "--show-toplevel"], cwd=selected)
    if probe.returncode != 0:
        name = selected.name
        if not name:
            raise DiscoveryError(
                [f"{selected}: cannot derive a folder name for the selected directory"]
            )
        return [name]

    root = Path(_decode(probe.stdout).strip())
    problems: list[str] = []
    names: list[str] = []
    seen_names: set[str] = set()
    seen_paths: set[str] = set()

    def add_name(name: str) -> None:
        if name not in seen_names:
            seen_names.add(name)
            names.append(name)

    origin = _origin_url(root)
    root_name = repo_name_from_url(origin) if origin else ""
    if origin and not root_name:
        raise DiscoveryError(
            [f"{root}: cannot derive a repository name from origin URL {origin!r}"]
        )
    if not root_name:
        root_name = root.name
    add_name(root_name)

    def visit(
        repo_path: Path,
        *,
        git_dir: Path | None,
        commit: str | None,
        remote_url: str | None,
    ) -> None:
        key = os.path.normcase(os.path.abspath(str(repo_path)))
        if key in seen_paths:
            return
        seen_paths.add(key)

        try:
            if commit is not None:
                assert git_dir is not None
                links = _gitlinks_from_tree(git_dir, commit)
                modules = _gitmodules_from_tree(git_dir, commit)
            else:
                links = _gitlinks_from_index(repo_path)
                modules = _gitmodules_from_file(repo_path)
            current_git_dir = git_dir if git_dir is not None else _absolute_git_dir(repo_path)
        except OSError as exc:
            problems.append(f"{repo_path}: {exc}")
            return

        by_path: dict[str, tuple[str, str]] = {}
        for section, values in (modules or {}).items():
            rel_path = values.get("path")
            url = values.get("url")
            if rel_path and url:
                by_path.setdefault(rel_path, (section, url))

        for rel_path, recorded_commit in links:
            child_path = repo_path / rel_path
            mapping = by_path.get(rel_path)
            if mapping is None:
                problems.append(
                    f"{child_path}: recorded submodule {rel_path!r} has no .gitmodules URL mapping"
                )
                continue
            section, url = mapping
            resolved_url = resolve_submodule_url(remote_url, url)
            child_name = repo_name_from_url(resolved_url)
            if not child_name:
                problems.append(
                    f"{child_path}: cannot derive a repository name from submodule URL {url!r}"
                )
                continue
            add_name(child_name)

            if (child_path / ".git").exists():
                check = _git(["rev-parse", "--show-toplevel"], cwd=child_path)
                if check.returncode != 0:
                    problems.append(f"{child_path}: child repository cannot be inspected")
                    continue
                try:
                    child_git_dir = _absolute_git_dir(child_path)
                except OSError as exc:
                    problems.append(f"{child_path}: {exc}")
                    continue
                visit(
                    child_path,
                    git_dir=child_git_dir,
                    commit=None,
                    remote_url=resolved_url,
                )
                continue

            candidate = current_git_dir / "modules" / section
            if candidate.is_dir() and _commit_available(candidate, recorded_commit):
                visit(
                    child_path,
                    git_dir=candidate,
                    commit=recorded_commit,
                    remote_url=resolved_url,
                )
            else:
                problems.append(
                    f"{child_path}: submodule checkout is missing and recorded commit "
                    f"{recorded_commit} is not available in local Git objects"
                )

    try:
        root_git_dir = _absolute_git_dir(root)
    except OSError as exc:
        raise DiscoveryError([f"{root}: {exc}"]) from exc
    visit(root, git_dir=root_git_dir, commit=None, remote_url=origin)

    if problems:
        raise DiscoveryError(sorted(dict.fromkeys(problems)))
    if not names:
        raise DiscoveryError([f"{root}: discovery produced no repository names"])
    return names


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or not args[0].strip():
        print("usage: git-check.py <absolute-selected-directory>", file=sys.stderr)
        return 2
    try:
        projects = discover_projects(args[0])
    except DiscoveryError as exc:
        for problem in exc.problems:
            print(problem, file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"{args[0]}: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(json.dumps(projects, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
