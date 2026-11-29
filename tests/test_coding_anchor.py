"""Exercise the delivered installer in isolated Claude Code and OpenCode homes."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

RESOURCE = Path(__file__).resolve().parents[1] / "templates" / "coding-anchor-installer.md"
POINTER = "~/.munnin/permanent-layer.md"
UNIVERSAL = "## Universal\r\nCafé  \r\nRules"
CODING = "### Coding\nUse β, not the escaped string \\n."
CLAUDE_CONFIG = b"# Existing instructions\r\nKeep this"
OPENCODE_CONFIG = (
    b'{\n  "model": "example/model", "mcp": {"instructions": ["nested"]},'
    b' "instructions": ["keep.md"]\n}\n'
)
OPENCODE_JSONC = (
    "\ufeff// Réglages\r\n{\r\n"
    '  "$schema": "https://opencode.ai/config.json",\r\n'
    '  "mcp": {"instructions": ["nested"],},\r\n'
    '  "instructions": [\r\n    /* Keep these */ "keep.md",\r\n  ],\r\n'
    '  "model": "example/model", // trailing comma\r\n}\r\n'
).encode("utf-8")


def source(content, skipped=()):
    return {
        "version": "2026-11-29" if content else "",
        "hash": hashlib.sha256(content.encode("utf-8")).hexdigest()[:12],
        "content": content,
        "skipped": list(skipped),
    }


@pytest.fixture
def install(tmp_path):
    script = tmp_path / "coding-anchor-installer.py"
    script.write_bytes(RESOURCE.read_bytes())
    payload = tmp_path / "responses.json"
    home = tmp_path / "home"

    def run(harness, responses):
        payload.write_text(json.dumps(responses), encoding="utf-8")
        return subprocess.run(
            [
                sys.executable, str(script), "--home", str(home), "--harness", harness,
                "--responses", str(payload),
            ],
            capture_output=True,
            text=True,
        )

    return home, run


def assert_installed(anchor, body):
    stamp, actual = anchor.read_bytes().split(b"\n", 1)
    digest = hashlib.sha256(body).hexdigest()
    assert stamp == (
        f"<!-- permanent-layer version: 2026-11-29 sha256:{digest} mode:coding -->"
    ).encode("ascii")
    assert actual == body


def test_shared_anchor_round_trip_and_pointer_repair(install):
    home, run = install
    anchor = home / ".munnin" / "permanent-layer.md"
    claude = home / ".claude" / "CLAUDE.md"
    opencode = home / ".config" / "opencode" / "opencode.json"
    for path, initial in ((claude, CLAUDE_CONFIG), (opencode, OPENCODE_CONFIG)):
        path.parent.mkdir(parents=True)
        path.write_bytes(initial)

    responses = {
        "universal": source(UNIVERSAL, ["Missing universal conclusion"]),
        "coding": source(CODING, ["Missing coding conclusion"]),
    }
    body = f"{UNIVERSAL}\n\n{CODING}".encode()
    result = run("claude", responses)
    assert result.returncode == 0, result.stderr
    assert 'Munnin skipped: ["Missing universal conclusion"]' in result.stdout
    assert 'Hermod skipped: ["Missing coding conclusion"]' in result.stdout
    assert_installed(anchor, body)
    original_mtime = anchor.stat().st_mtime_ns
    assert opencode.read_bytes() == OPENCODE_CONFIG

    result = run("opencode", responses)
    assert result.returncode == 0, result.stderr
    assert "Anchor current" in result.stdout
    assert "Pointer updated" in result.stdout
    assert anchor.stat().st_mtime_ns == original_mtime
    pointers = {
        claude: CLAUDE_CONFIG + f"\r\n@{POINTER}\r\n".encode(),
        opencode: OPENCODE_CONFIG.replace(b'"keep.md"', f'"keep.md", "{POINTER}"'.encode()),
    }
    for path, expected in pointers.items():
        assert path.read_bytes() == expected

    # Model the exact universal writer's stamp and shared path.
    universal = responses["universal"]
    stamp = f"<!-- permanent-layer version: {universal['version']} sha256:{universal['hash']} -->\n"
    anchor.write_bytes((stamp + UNIVERSAL).encode())
    result = run("claude", responses)
    assert result.returncode == 0, result.stderr
    assert "Anchor updated" in result.stdout
    assert_installed(anchor, body)

    for harness in ("claude", "opencode"):
        result = run(harness, responses)
        assert result.returncode == 0, result.stderr
        assert "Anchor current" in result.stdout
        assert "Pointer current" in result.stdout
    for path, expected in pointers.items():
        assert path.read_bytes() == expected


def test_hash_tracks_each_source_and_accepts_an_empty_coding_lane(install):
    home, run = install
    anchor = home / ".munnin" / "permanent-layer.md"
    for universal, coding in (("Universal", ""), ("Universal", "Coding"), ("Updated", "Coding")):
        result = run("opencode", {"universal": source(universal), "coding": source(coding)})
        assert result.returncode == 0, result.stderr
        assert_installed(anchor, "\n\n".join(filter(None, (universal, coding))).encode())


@pytest.mark.parametrize(
    ("harness", "key", "invalid", "name"),
    [
        ("claude", "coding", None, "Hermod"),
        ("opencode", "universal", {"error": "unavailable"}, "Munnin"),
        ("opencode", "coding", {**source("Original"), "content": "Truncated"}, "Hermod"),
        ("claude", "universal", {**source("Valid"), "skipped": [False]}, "Munnin"),
    ],
)
def test_invalid_sources_leave_anchor_and_pointers_untouched(install, harness, key, invalid, name):
    home, run = install
    anchor = home / ".munnin" / "permanent-layer.md"
    claude = home / ".claude" / "CLAUDE.md"
    opencode = home / ".config" / "opencode" / "opencode.json"
    for path, initial in (
        (anchor, b"previous anchor"), (claude, CLAUDE_CONFIG), (opencode, OPENCODE_CONFIG),
    ):
        path.parent.mkdir(parents=True)
        path.write_bytes(initial)
    before = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (anchor, claude, opencode)
    }
    responses = {"universal": source(UNIVERSAL), "coding": source(CODING)}
    if invalid is None:
        del responses[key]
    else:
        responses[key] = invalid
    result = run(harness, responses)
    assert result.returncode == 1
    assert name in result.stderr
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before} == before


def test_opencode_jsonc_with_a_pointer_is_left_byte_identical(install):
    home, run = install
    path = home / ".config" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    initial = OPENCODE_JSONC.replace(
        b'"keep.md",', f'"keep.md", // Unrelated instruction\r\n    "{POINTER}",'.encode()
    )
    path.write_bytes(initial)
    original_mtime = path.stat().st_mtime_ns
    responses = {"universal": source(UNIVERSAL), "coding": source(CODING)}
    result = run("opencode", responses)
    assert result.returncode == 0, result.stderr
    assert f"Pointer current: {path}" in result.stdout
    assert path.read_bytes() == initial
    assert path.stat().st_mtime_ns == original_mtime
    assert not path.with_suffix(".json").exists()
    assert_installed(home / ".munnin" / "permanent-layer.md", f"{UNIVERSAL}\n\n{CODING}".encode())


def test_opencode_jsonc_repairs_only_the_existing_config(install):
    home, run = install
    path = home / ".config" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    path.write_bytes(OPENCODE_JSONC)
    responses = {"universal": source(UNIVERSAL), "coding": source(CODING)}
    result = run("opencode", responses)
    assert result.returncode == 0, result.stderr
    assert f"Pointer updated: {path}" in result.stdout
    expected = OPENCODE_JSONC.replace(b'"keep.md"', f'"keep.md", "{POINTER}"'.encode())
    assert path.read_bytes() == expected
    original_mtime = path.stat().st_mtime_ns

    result = run("opencode", responses)
    assert result.returncode == 0, result.stderr
    assert f"Pointer current: {path}" in result.stdout
    assert path.read_bytes() == expected
    assert path.stat().st_mtime_ns == original_mtime
    assert not path.with_suffix(".json").exists()


def test_opencode_json_and_jsonc_are_ambiguous_even_with_a_pointer(install):
    home, run = install
    path = home / ".config" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    initial = OPENCODE_JSONC.replace(b'"keep.md"', f'"{POINTER}"'.encode())
    path.write_bytes(initial)
    plain = path.with_suffix(".json")
    plain.write_bytes(OPENCODE_CONFIG)
    responses = {"universal": source(UNIVERSAL), "coding": source(CODING)}
    result = run("opencode", responses)
    assert result.returncode == 3
    assert "both opencode.json and opencode.jsonc exist" in result.stderr
    assert path.read_bytes() == initial
    assert plain.read_bytes() == OPENCODE_CONFIG


def test_malformed_pointer_target_reports_partial_and_retry_repairs_it(install):
    home, run = install
    anchor = home / ".munnin" / "permanent-layer.md"
    opencode = home / ".config" / "opencode" / "opencode.json"
    opencode.parent.mkdir(parents=True)
    malformed = b'{"instructions": "not an array"}'
    opencode.write_bytes(malformed)
    responses = {"universal": source(UNIVERSAL), "coding": source(CODING)}
    result = run("opencode", responses)
    assert result.returncode == 3
    assert "Partial:" in result.stderr and "opencode.json" in result.stderr
    assert "Anchor updated" in result.stdout
    assert_installed(anchor, f"{UNIVERSAL}\n\n{CODING}".encode())
    assert opencode.read_bytes() == malformed
    opencode.write_bytes(OPENCODE_CONFIG)
    result = run("opencode", responses)
    assert result.returncode == 0, result.stderr
    assert "Anchor current" in result.stdout
    assert "Pointer updated" in result.stdout


def test_claude_pointer_filesystem_failure_is_partial(install):
    home, run = install
    home.mkdir()
    blocked_directory = home / ".claude"
    blocked_directory.write_bytes(b"existing file")
    result = run("claude", {"universal": source(UNIVERSAL), "coding": source(CODING)})
    assert result.returncode == 3
    assert "Partial:" in result.stderr and "CLAUDE.md" in result.stderr
    assert blocked_directory.read_bytes() == b"existing file"
    assert_installed(home / ".munnin" / "permanent-layer.md", f"{UNIVERSAL}\n\n{CODING}".encode())
