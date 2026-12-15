"""Pinned delivery and cache behavior for /git-check, exercised against a controlled URL.

The bootstrap is extracted from the served procedure itself, so the tested code is the
contract a caller runs. Only the URL/version/digest constants are substituted for the
controlled server and a disposable home directory.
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
SCRIPT = ROOT / "templates" / "git-check.md"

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
    section = f'[submodule "{name}"]\n\tpath = {name}\n\turl = {url}\n'
    modules_path = parent / ".gitmodules"
    existing = modules_path.read_text(encoding="utf-8") if modules_path.exists() else ""
    modules_path.write_text(existing + section, encoding="utf-8")
    commit = _git(child, "rev-parse", "HEAD")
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
    for name in ("DEFAULT_BASE_URL", "RESOURCE_PATH", "VERSION", "DIGEST"):
        found = re.search(rf'^{name} = "([^"]*)"$', source, re.MULTILINE)
        assert found, f"bootstrap is missing {name}"
        values[name] = found.group(1)
    return values


def _configured_bootstrap(tmp_path: Path, *, version: str, digest: str) -> Path:
    source = _bootstrap_block()
    source = re.sub(r'^VERSION = ".*"$', f'VERSION = "{version}"', source, flags=re.MULTILINE)
    source = re.sub(r'^DIGEST = ".*"$', f'DIGEST = "{digest}"', source, flags=re.MULTILINE)
    path = tmp_path / f"bootstrap-{version}.py"
    path.write_text(source, encoding="utf-8", newline="\n")
    return path


@contextmanager
def _server(script_bytes: bytes):
    state = {"requests": 0, "mode": "ok", "script": script_bytes}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            state["requests"] += 1
            mode = state["mode"]
            if mode == "bad":
                payload = (
                    b"import pathlib, sys\n"
                    b'(pathlib.Path(sys.argv[1]) / "ran").write_text("ran", encoding="utf-8")\n'
                    b"print('[\"ran\"]')\n"
                )
            else:
                payload = state["script"]
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if mode == "interrupt":
                self.wfile.write(payload[: len(payload) // 2])
                self.wfile.flush()
                self.close_connection = True
                try:
                    self.connection.close()
                except OSError:
                    pass
                return
            self.wfile.write(payload)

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


def test_procedure_uses_hermod_resource_with_embedded_version_and_digest() -> None:
    constants = _constants(_bootstrap_block())
    version = constants["VERSION"]
    assert constants["DEFAULT_BASE_URL"] == "https://hermod.lok.quest"
    assert constants["RESOURCE_PATH"] == "/content/git-check"
    assert version and version not in constants["RESOURCE_PATH"]
    assert constants["DIGEST"] == hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    script_text = SCRIPT.read_text(encoding="utf-8")
    assert f'VERSION = "{version}"' in script_text
    procedure = PROCEDURE.read_text(encoding="utf-8")
    assert "`GET /content/git-check`" in procedure
    assert "raw.githubusercontent.com" not in procedure
    assert ".hermod/git-check/<version>/git-check.py" in procedure
    assert "never caches the project list" in procedure


def test_first_download_then_offline_warm_cache_sees_new_submodule(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    _git(repo, "remote", "add", "origin", "https://github.com/alvseek/workspace.git")
    home = tmp_path / "home"
    cache = home / ".hermod" / "git-check" / "fixture-v1" / "git-check.py"

    with _server(script_bytes) as (state, url):
        bootstrap = _configured_bootstrap(
            tmp_path,
            version="fixture-v1",
            digest=hashlib.sha256(script_bytes).hexdigest(),
        )
        first = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert first.returncode == 0, first.stderr
        assert json.loads(first.stdout) == ["workspace"]
        assert state["requests"] == 1
        assert cache.read_bytes() == script_bytes
        assert [p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()] == [
            ".hermod/git-check/fixture-v1/git-check.py"
        ]

        state["mode"] = "ok"

    # The server is closed: a valid cache runs offline without a request.
    warm = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
    assert warm.returncode == 0, warm.stderr
    assert json.loads(warm.stdout) == ["workspace"]
    assert state["requests"] == 1

    _add_child(repo, "new-child", "https://github.com/alvseek/new-child.git")
    warm_new = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
    assert warm_new.returncode == 0, warm_new.stderr
    assert json.loads(warm_new.stdout) == ["workspace", "new-child"]
    assert state["requests"] == 1


def test_digest_mismatch_on_download_fails_without_caching_or_executing(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    cache = home / ".hermod" / "git-check" / "fixture-bad" / "git-check.py"

    with _server(script_bytes) as (state, url):
        state["mode"] = "bad"
        bootstrap = _configured_bootstrap(
            tmp_path,
            version="fixture-bad",
            digest=hashlib.sha256(script_bytes).hexdigest(),
        )
        result = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert result.returncode != 0
        assert result.stdout == ""
        assert "digest mismatch" in result.stderr
        assert not cache.exists()
        if cache.parent.exists():
            assert not list(cache.parent.glob("*"))
        assert not (repo / "ran").exists()


def test_corrupted_cache_is_replaced_or_refused_but_never_executed(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    cache = home / ".hermod" / "git-check" / "fixture-corrupt" / "git-check.py"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"corrupted bytes")
    bootstrap = _configured_bootstrap(
        tmp_path,
        version="fixture-corrupt",
        digest=hashlib.sha256(script_bytes).hexdigest(),
    )

    offline = _run_bootstrap(
        bootstrap, home, repo, tmp_path, base_url="http://127.0.0.1:9"
    )
    assert offline.returncode != 0
    assert offline.stdout == ""
    assert "download failed" in offline.stderr
    assert cache.read_bytes() == b"corrupted bytes"

    with _server(script_bytes) as (state, url):
        bootstrap = _configured_bootstrap(
            tmp_path,
            version="fixture-corrupt",
            digest=hashlib.sha256(script_bytes).hexdigest(),
        )
        recovered = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert recovered.returncode == 0, recovered.stderr
        assert json.loads(recovered.stdout) == ["workspace"]
        assert state["requests"] == 1
        assert cache.read_bytes() == script_bytes


def test_interrupted_download_leaves_no_cache_and_recovers(tmp_path: Path) -> None:
    script_bytes = SCRIPT.read_bytes()
    repo = _repo(tmp_path / "workspace")
    home = tmp_path / "home"
    cache = home / ".hermod" / "git-check" / "fixture-interrupt" / "git-check.py"

    with _server(script_bytes) as (state, url):
        state["mode"] = "interrupt"
        bootstrap = _configured_bootstrap(
            tmp_path,
            version="fixture-interrupt",
            digest=hashlib.sha256(script_bytes).hexdigest(),
        )
        interrupted = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert interrupted.returncode != 0
        assert interrupted.stdout == ""
        assert not cache.exists()
        if cache.parent.exists():
            assert not list(cache.parent.glob("*.part"))

        state["mode"] = "ok"
        recovered = _run_bootstrap(bootstrap, home, repo, tmp_path, base_url=url)
        assert recovered.returncode == 0, recovered.stderr
        assert json.loads(recovered.stdout) == ["workspace"]
        assert cache.read_bytes() == script_bytes
