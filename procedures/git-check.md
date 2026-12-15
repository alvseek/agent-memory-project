+++
format_version = 2
id = "git-check"
kind = "procedure"
title = "Git Check"
description = "Discover the coding awakening's home-first project set from a selected directory."
argument_name = "directory"
argument_description = "the absolute selected directory, normally the current working directory"
+++
# Git Check

Discover the home-first project list for a coding awakening from the selected directory.

## Arguments

`$ARGUMENTS`

`directory` — the absolute selected directory, including paths with spaces. If it is omitted, ask for the current full directory; do not guess.

## Procedure

1. **Run the Hermod resource bootstrap with the selected directory.** Save the Python block below as a private temporary `.py` file and run it with Python 3.12+, passing the selected directory as the single argument and quoting a path that contains spaces:

   ```text
   python <bootstrap.py> "<directory>"
   ```

   The bootstrap owns checking, installing and caching the discovery script; no version or digest constant lives in this procedure:

   - The script is the Hermod script resource at `GET /content/git-check`. The bootstrap defaults to the public deployment `https://hermod.lok.quest`; set `HERMOD_BASE_URL` when the connected Hermod deployment has another base URL (for example `http://127.0.0.1:8210` in local QA). The URL carries no version.
   - The installed copy lives at `~/.hermod/git-check/current/git-check.py` with its ETag beside it at `~/.hermod/git-check/current/git-check.etag`.
   - Each run sends a conditional `GET` with `If-None-Match` set to the installed ETag. A `304 Not Modified` runs the installed copy without downloading the script. A `200 OK` verifies the downloaded bytes against the resource ETag, atomically replaces the installed copy and ETag, then runs it.
   - If Hermod is unreachable or returns an error, a valid installed copy is used with a notice on stderr; with no valid installed copy the command fails.
   - The bootstrap never caches the project list.

```python
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://hermod.lok.quest"
RESOURCE_PATH = "/content/git-check"
CACHE_DIR = Path.home() / ".hermod" / "git-check" / "current"
SCRIPT_PATH = CACHE_DIR / "git-check.py"
ETAG_PATH = CACHE_DIR / "git-check.etag"


def fail(message):
    print(message, file=sys.stderr)
    raise SystemExit(1)


def etag_for(data):
    return '"' + hashlib.sha256(data).hexdigest() + '"'


def read_installed():
    if not SCRIPT_PATH.is_file() or not ETAG_PATH.is_file():
        return None, None
    data = SCRIPT_PATH.read_bytes()
    etag = ETAG_PATH.read_text(encoding="utf-8").strip()
    if etag and etag == etag_for(data):
        return data, etag
    return None, None


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".git-check-", suffix=".part")
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def run(cached, directory):
    raise SystemExit(subprocess.run([sys.executable, str(cached), directory]).returncode)


if len(sys.argv) != 2 or not sys.argv[1].strip():
    fail("usage: git-check bootstrap <absolute-selected-directory>")
directory = sys.argv[1]
base_url = os.environ.get("HERMOD_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
url = base_url + RESOURCE_PATH
cached_data, cached_etag = read_installed()

request = urllib.request.Request(url)
if cached_etag:
    request.add_header("If-None-Match", cached_etag)
try:
    with urllib.request.urlopen(request, timeout=30) as response:
        status = response.status
        data = response.read()
        header_etag = (response.headers.get("ETag") or "").strip()
except urllib.error.HTTPError as exc:
    if exc.code == 304 and cached_data is not None:
        run(SCRIPT_PATH, directory)
    if cached_data is not None:
        print(f"git-check: using cached script ({exc})", file=sys.stderr)
        run(SCRIPT_PATH, directory)
    fail(f"git-check resource unavailable: {exc}")
except Exception as exc:
    if cached_data is not None:
        print(f"git-check: using cached script ({exc})", file=sys.stderr)
        run(SCRIPT_PATH, directory)
    fail(f"git-check resource unavailable: {exc}")

if status == 304:
    if cached_data is None:
        fail("git-check received 304 without a valid cached script")
    run(SCRIPT_PATH, directory)

if status != 200:
    if cached_data is not None:
        print(f"git-check: using cached script (HTTP {status})", file=sys.stderr)
        run(SCRIPT_PATH, directory)
    fail(f"git-check resource returned HTTP {status}")

expected_etag = etag_for(data)
if header_etag and header_etag != expected_etag:
    if cached_data is not None:
        print("git-check: using cached script (resource ETag mismatch)", file=sys.stderr)
        run(SCRIPT_PATH, directory)
    fail("git-check resource ETag does not match downloaded bytes")
try:
    write_atomic(SCRIPT_PATH, data)
    write_atomic(ETAG_PATH, (expected_etag + "\n").encode("utf-8"))
except Exception as exc:
    if cached_data is not None:
        print(f"git-check: using cached script (cache write failed: {exc})", file=sys.stderr)
        run(SCRIPT_PATH, directory)
    fail(f"git-check cache write failed: {exc}")
run(SCRIPT_PATH, directory)
```

2. **Use its output as the project set.** Successful stdout is exactly one nonempty JSON array of repository names, home first. Pass that array unchanged as the project set to the awakening. If the command exits non-zero, report each affected path printed on stderr and stop; do not call awakening with a partial array, and do not reconstruct the list by hand.

3. **Include every recorded submodule.** Discovery includes every recorded gitlink; the push-exclude policy governs pushing only and does not filter the project set.
