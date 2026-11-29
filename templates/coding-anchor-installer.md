#!/usr/bin/env python3
# Coding Anchor Installer

"""Verify both memory exports and install the shared local coding anchor."""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from codecs import BOM_UTF8
from datetime import date
from pathlib import Path

ANCHOR = "~/.munnin/permanent-layer.md"
SOURCE_KEYS = {"version", "hash", "content", "skipped"}
JSON_STRING = r'"(?:\\.|[^"\\])*"'
JSONC_COMMENTS = re.compile(JSON_STRING + r"|//[^\r\n]*|/\*[\s\S]*?\*/")
JSONC_TRAILING_COMMAS = re.compile(JSON_STRING + r"|,(?=\s*[\]}])")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


DECODER = json.JSONDecoder(object_pairs_hook=unique_keys, parse_constant=reject_constant)


def verified_source(responses, key, name):
    source = responses.get(key)
    if not isinstance(source, dict) or source.keys() != SOURCE_KEYS:
        raise ValueError(f"{name}: missing or invalid response")
    version = source["version"]
    digest = source["hash"]
    content = source["content"]
    skipped = source["skipped"]
    if (
        not isinstance(version, str)
        or not isinstance(digest, str)
        or not isinstance(content, str)
        or not isinstance(skipped, list)
        or not all(isinstance(item, str) for item in skipped)
    ):
        raise ValueError(f"{name}: invalid response fields")
    if version:
        try:
            if date.fromisoformat(version).isoformat() != version:
                raise ValueError
        except ValueError:
            raise ValueError(f"{name}: invalid version date") from None
    try:
        body = content.encode("utf-8")
    except UnicodeError:
        raise ValueError(f"{name}: content is not valid UTF-8 text") from None
    if digest != hashlib.sha256(body).hexdigest()[:12]:
        raise ValueError(f"{name}: content hash mismatch")
    return version, body, skipped


def prepare_anchor(response_bytes):
    responses = DECODER.decode(response_bytes.decode("utf-8-sig"))
    if not isinstance(responses, dict):
        raise ValueError("expected an object containing the universal and coding responses")
    universal = verified_source(responses, "universal", "Munnin")
    coding = verified_source(responses, "coding", "Hermod")
    body = b"\n\n".join(block for block in (universal[1], coding[1]) if block)
    digest = hashlib.sha256(body).hexdigest()
    version = max(universal[0], coding[0]) or "empty"
    stamp = f"<!-- permanent-layer version: {version} sha256:{digest} mode:coding -->\n"
    return stamp.encode("ascii") + body, digest, {"Munnin": universal[2], "Hermod": coding[2]}


def read_current(path):
    if path.is_symlink():
        raise ValueError(f"refusing to replace symbolic link: {path}")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def replace_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = None
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(temp.name)
    try:
        with temp:
            temp.write(data)
        if mode is not None:
            staged.chmod(mode)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def claude_pointer(current):
    line = f"@{ANCHOR}".encode("ascii")
    if any(existing.rstrip() == line for existing in current.removeprefix(BOM_UTF8).splitlines()):
        return current
    newline = b"\r\n" if b"\r\n" in current else b"\n"
    separator = newline if current and not current.endswith(b"\n") else b""
    return current + separator + line + newline


def mask_jsonc(text):
    # Mask comments and trailing commas without shifting offsets into the original text.
    def mask_comment(match):
        token = match.group()
        return re.sub(r"[^\r\n]", " ", token) if token.startswith("/") else token

    masked = JSONC_COMMENTS.sub(mask_comment, text)

    def mask_comma(match):
        if match.group() == "," and not masked[:match.start()].rstrip().endswith(("[", "{")):
            return " "
        return match.group()

    return JSONC_TRAILING_COMMAS.sub(mask_comma, masked)


def opencode_pointer(current, *, jsonc):
    bom = BOM_UTF8 if current.startswith(BOM_UTF8) else b""
    text = current[len(bom):].decode("utf-8")
    parsed = mask_jsonc(text) if jsonc else text
    config = DECODER.decode(parsed)
    if not isinstance(config, dict):
        raise ValueError("OpenCode configuration must be a JSON object")
    instructions = config.get("instructions", [])
    if not isinstance(instructions, list) or not all(
        isinstance(item, str) for item in instructions
    ):
        raise ValueError("OpenCode instructions must be an array of strings")
    if ANCHOR in instructions:
        return current

    pointer = json.dumps(ANCHOR)
    if "instructions" in config:
        # Walk top-level keys to find the existing array without reserializing other fields.
        cursor = parsed.index("{") + 1
        for key in config:
            cursor += len(parsed[cursor:]) - len(parsed[cursor:].lstrip())
            _, key_end = DECODER.raw_decode(parsed, cursor)
            value_start = parsed.index(":", key_end) + 1
            value_start += len(parsed[value_start:]) - len(parsed[value_start:].lstrip())
            _, value_end = DECODER.raw_decode(parsed, value_start)
            if key == "instructions":
                break
            cursor = parsed.index(",", value_end) + 1
        closing, count, entry = value_end - 1, len(instructions), pointer
    else:
        closing, count, entry = parsed.rindex("}"), len(config), f'"instructions": [{pointer}]'
    offset = len(parsed[:closing].rstrip())
    addition = (", " if count else "") + entry
    return bom + (text[:offset] + addition + text[offset:]).encode("utf-8")


def opencode_target(path):
    jsonc = path.with_suffix(".jsonc")
    if jsonc.exists() or jsonc.is_symlink():
        if path.exists() or path.is_symlink():
            raise ValueError(
                f"both {path.name} and {jsonc.name} exist; pointer target is ambiguous"
            )
        return jsonc
    return path


def install_pointer(path, harness):
    current = read_current(path)
    if harness == "claude":
        desired = claude_pointer(current if current is not None else b"")
    else:
        desired = opencode_pointer(
            current if current is not None else b"{}\n", jsonc=path.suffix == ".jsonc"
        )
    if current == desired:
        return "current"
    replace_bytes(path, desired)
    return "updated"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", choices=("claude", "opencode"), required=True)
    parser.add_argument(
        "--responses", type=Path, required=True, help="UTF-8 JSON export of both tools"
    )
    parser.add_argument("--home", type=Path, help="explicit home directory for isolated installs")
    args = parser.parse_args()

    try:
        desired, digest, skipped = prepare_anchor(args.responses.read_bytes())
        home = args.home.resolve() if args.home is not None else Path.home()
        path = home / ANCHOR.removeprefix("~/")
        changed = read_current(path) != desired
        if changed:
            replace_bytes(path, desired)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Failed: {error}", file=sys.stderr)
        return 1

    print(f"Anchor {'updated' if changed else 'current'}: {path} (coding, sha256:{digest})")
    for name, rules in skipped.items():
        print(f"{name} skipped: {json.dumps(rules) if rules else 'none'}")
    pointer = home / {
        "claude": ".claude/CLAUDE.md",
        "opencode": ".config/opencode/opencode.json",
    }[args.harness]
    try:
        if args.harness == "opencode":
            pointer = opencode_target(pointer)
        status = install_pointer(pointer, args.harness)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Partial: could not install pointer at {pointer}: {error}", file=sys.stderr)
        return 3

    print(f"Pointer {status}: {pointer}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
