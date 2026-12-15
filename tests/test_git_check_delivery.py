"""ETag-based delivery and cache behavior for /git-check against a controlled URL.

The bootstrap is extracted from the served procedure itself, so the tested code is the
contract a caller runs. Only the controlled server and disposable home are substituted;
the resource path and default public base URL stay as authored.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROCEDURE = ROOT / "procedures" / "git-check.md"
SCRIPT = ROOT / "scripts" / "git-check.py"

_GIT_FLAGS = [
    "-c", "user.name=Tester",
    "-c", "user.email=tester@example.com",
    "-c", "core.autocrlf=false",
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


def _repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    (path / "seed.md").write_text("seed\n", encoding="utf-8")
    _git(path, "add", "seed.md")
    _git(path, "commit", "-q", "-m", "seed")
    return path


def _add_child(parent: Path, name: str, url: str) -> None:
    child = _repo(parent / name)
    commit = _git(child, "rev-parse", "HEAD")
    section = f'[submodule "{name}"]\n\tpath = {name}\n\turl = {url}\n'
    modules_path = parent / ".gitmodules"
    existing = modules_path.read_text(encoding="utf-8") if modules_path.exists() else ""
    modules_path.write_text(existing + section, encoding="utf-8")
    _git(parent, "update-index", "--add", "--cacheinfo", f"160000,{commit},{name}")
    _git(parent, "add", ".gitmodules")
    _git(parent, "commit", "-q", "-m", f"add {name}")


def _bootstrap_block() -> str:
    text = PROCEDURE.read_text(encoding="utf-8")
    match = re.search(r"(?m)^```python\n(.*?)\n^```$", text, re.DOTALL)
    assert match, "git-check procedure has no python bootstrap block"
    block = match.group(1)
    assert block.startswith("import hashlib\n"), "bootstrap block must not be indented"
    return block


def _constants(source: str) -> dict[str, str]:
    values = {}
    for name in ("DEFAULT_BASE_URL", "RESOURCE_PATH"):
        found = re.search(rf'^{name} = "([^"]*)"$', source, re.MULTILINE)
        assert found, f"bootstrap is missing {name}"
        values[name] = found.group(1)
    return values


def _etag(data: bytes) -> str:
    return '"' + hashlib.sha256(data).hexdigest() + '"'


def _matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    for raw in header.split(","):
        candidate = raw.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == etag:
            return True
    return False


@contextmanager
def _server(script_bytes: bytes):
    state = {
        "requests": 0,
        "body_downloads": 0,
        "mode": "ok",
        "script": script_bytes,
        "last_if_none_match": None,
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            state["requests"] += 1
            state["last_if_none_match"] = self.headers.get("If-None-Match")
            if state["mode"] == "error":
                self.send_response(500)
                self.end_headers()
                return
            data = state["script"]
            etag = '"bogus"' if state["mode"] == "wrong_etag" else _etag(data)
            if (
                state["mode"] not in {"interrupt", "wrong_etag"}
                and _matches(state["last_if_none_match"], etag)
            ):
                self.send_response(304)
                self.send_header("ETag", etag)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("ETag", etag)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if state["mode"] == "interrupt":
                self.wfile.write(data[: len(data) // 2])
                self.wfile.flush()
                self.close_connection = True
                try:
                    self.connection.close()
                except OSError:
                    pass
                return
            state["body_downloads"] += 1
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _run_bootstrap(
    bootstrap: Path,
    home: Path,
    directory: Path,
    cwd: Path,
    base_url: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    env.pop("HERMOD_BASE_URL", None)
    if base_url is not None:
        env["HERMOD_BASE_URL"] = base_url
    return subprocess.run(
        [sys.executable, str(bootstrap), str(directory)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_procedure_uses_hermod_script_resource_without_version_or_digest_constants() -> None:
    source = _bootstrap_block()
    constants = _constants(source)
    assert constants["DEFAULT_BASE_URL"] == "https://hermod.lok.quest"
    assert constants["RESOURCE_PATH"] == "/content/git-check"
    assert "VERSION" not in source
    assert "DIGEST" not in source
    assert SCRIPT.is_file()
    assert not (ROOT / "templates" / "git-check.md").exists()
    procedure = PROCEDURE.read_text(encoding="utf-8")
    assert "`GET /content/git-check`" in procedure
    assert "raw.githubusercontent.com" not in procedure
    assert "~/.hermod/git-check/current/git-check.py" in procedure
    assert "~/.hermod/git-check/current/git-check.etag" in procedure
    assert "If-None-Match" in procedure
    assert "never caches the project list" in procedure


def test_first_download_then_304_warm_cache_update_and_offline_fallback(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    _git(repo, "remote", "add", "origin", "https://github.com/alvseek/workspace.git")
    home = tmp_path / "home"
    cache_dir = home / ".hermod" / "git-check" / "current"
    cache = cache_dir / "git-check.py"
    etag_file = cache_dir / "git-check.etag"
    bootstrap = tmp_path / "bootstrap.py"
    bootstrap.write_text(_bootstrap_block(), encoding="utf-8", newline="\n")

    with _server(script_bytes) as (state, url):
        first = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert first.returncode == 0, first.stderr
        assert json.loads(first.stdout) == ["workspace"]
        assert state["requests"] == 1
        assert state["body_downloads"] == 1
        assert state["last_if_none_match"] is None
        assert cache.read_bytes() == script_bytes
        assert etag_file.read_text(encoding="utf-8").strip() == _etag(script_bytes)
        assert sorted(
            p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()
        ) == [
            ".hermod/git-check/current/git-check.etag",
            ".hermod/git-check/current/git-check.py",
        ]

        warm = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert warm.returncode == 0, warm.stderr
        assert json.loads(warm.stdout) == ["workspace"]
        assert state["requests"] == 2
        assert state["body_downloads"] == 1
        assert state["last_if_none_match"] == _etag(script_bytes)

        updated = script_bytes + b"\n# updated resource bytes\n"
        state["script"] = updated
        changed = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert changed.returncode == 0, changed.stderr
        assert json.loads(changed.stdout) == ["workspace"]
        assert state["requests"] == 3
        assert state["body_downloads"] == 2
        assert cache.read_bytes() == updated
        assert etag_file.read_text(encoding="utf-8").strip() == _etag(updated)

        _add_child(repo, "new-child", "https://github.com/alvseek/new-child.git")
        warm_new = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert warm_new.returncode == 0, warm_new.stderr
        assert json.loads(warm_new.stdout) == ["workspace", "new-child"]
        assert state["body_downloads"] == 2

    offline = _run_bootstrap(
        bootstrap, home, repo, tmp_path, base_url="http://127.0.0.1:9"
    )
    assert offline.returncode == 0, offline.stderr
    assert json.loads(offline.stdout) == ["workspace", "new-child"]
    assert "using cached script" in offline.stderr


def test_first_run_offline_without_cache_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    bootstrap = tmp_path / "bootstrap.py"
    bootstrap.write_text(_bootstrap_block(), encoding="utf-8", newline="\n")

    result = _run_bootstrap(
        bootstrap, home, repo, tmp_path, base_url="http://127.0.0.1:9"
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert "resource unavailable" in result.stderr


def test_http_error_falls_back_to_valid_installed_copy(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    bootstrap = tmp_path / "bootstrap.py"
    bootstrap.write_text(_bootstrap_block(), encoding="utf-8", newline="\n")

    with _server(script_bytes) as (state, url):
        first = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert first.returncode == 0, first.stderr
        state["mode"] = "error"
        fallback = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert fallback.returncode == 0, fallback.stderr
        assert json.loads(fallback.stdout) == ["workspace"]
        assert "using cached script" in fallback.stderr


def test_mismatched_resource_etag_fails_without_caching_or_executing(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    bootstrap = tmp_path / "bootstrap.py"
    bootstrap.write_text(_bootstrap_block(), encoding="utf-8", newline="\n")
    cache = home / ".hermod" / "git-check" / "current" / "git-check.py"

    with _server(script_bytes) as (state, url):
        state["mode"] = "wrong_etag"
        result = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert result.returncode != 0
        assert result.stdout == ""
        assert "resource ETag does not match downloaded bytes" in result.stderr
        assert not cache.exists()
        assert not (repo / "ran").exists()


def test_corrupted_cache_refused_offline_and_repaired_online(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    bootstrap = tmp_path / "bootstrap.py"
    bootstrap.write_text(_bootstrap_block(), encoding="utf-8", newline="\n")
    cache_dir = home / ".hermod" / "git-check" / "current"
    cache_dir.mkdir(parents=True)
    (cache_dir / "git-check.py").write_bytes(b"corrupted bytes")
    (cache_dir / "git-check.etag").write_text(_etag(b"corrupted bytes") + "\n", encoding="utf-8")

    offline = _run_bootstrap(
        bootstrap, home, repo, tmp_path, base_url="http://127.0.0.1:9"
    )
    assert offline.returncode != 0
    assert offline.stdout == ""
    assert (cache_dir / "git-check.py").read_bytes() == b"corrupted bytes"

    with _server(script_bytes) as (state, url):
        repaired = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert repaired.returncode == 0, repaired.stderr
        assert json.loads(repaired.stdout) == ["workspace"]
        assert state["requests"] == 1
        assert state["body_downloads"] == 1
        assert (cache_dir / "git-check.py").read_bytes() == script_bytes


def test_interrupted_download_leaves_no_cache_and_recovers(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    bootstrap = tmp_path / "bootstrap.py"
    bootstrap.write_text(_bootstrap_block(), encoding="utf-8", newline="\n")
    cache_dir = home / ".hermod" / "git-check" / "current"

    with _server(script_bytes) as (state, url):
        state["mode"] = "interrupt"
        interrupted = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert interrupted.returncode != 0
        assert interrupted.stdout == ""
        assert not (cache_dir / "git-check.py").exists()
        if cache_dir.exists():
            assert not list(cache_dir.glob("*.part"))

        state["mode"] = "ok"
        recovered = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert recovered.returncode == 0, recovered.stderr
        assert json.loads(recovered.stdout) == ["workspace"]
        assert (cache_dir / "git-check.py").read_bytes() == script_bytes
