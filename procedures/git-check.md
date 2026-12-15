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

1. **Run the pinned bootstrap with the selected directory.** Save the Python block below as a private temporary `.py` file and run it with Python 3.12+, passing the selected directory as the single argument and quoting a path that contains spaces:

   ```text
   python <bootstrap.py> "<directory>"
   ```

   The bootstrap owns delivery and caching of the discovery script:

   - The script is the Hermod resource at `GET /content/git-check`. The bootstrap defaults to the public deployment `https://hermod.lok.quest`; set `HERMOD_BASE_URL` when the connected Hermod deployment has another base URL (for example `http://127.0.0.1:8210` in local QA). The URL carries no version.
   - The script version `2026-12-15` and full SHA-256 digest `b53bd839b82dfa4e3be54c6fb889efd33a0e50e10427d19c107a5595417701ed` are embedded constants in the bootstrap and the script carries the same embedded version.
   - The cached script lives under the user's `.hermod` directory at `.hermod/git-check/<version>/git-check.py`.
   - A cache hit is executed only after its SHA-256 equals the pinned digest; a matching cache needs no download and works offline.
   - A missing or mismatched cache is downloaded to a temporary file in the same cache directory. The download is verified against the pinned digest and replaces the cached script atomically only after it matches. An interrupted or mismatched download never runs the script, never replaces a cache, and cleans up its temporary file.
   - The bootstrap never caches the project list.

```python
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://hermod.lok.quest"
RESOURCE_PATH = "/content/git-check"
VERSION = "2026-12-15"
DIGEST = "b53bd839b82dfa4e3be54c6fb889efd33a0e50e10427d19c107a5595417701ed"
URL = os.environ.get("HERMOD_BASE_URL", DEFAULT_BASE_URL).rstrip("/") + RESOURCE_PATH


def fail(message):
    print(message, file=sys.stderr)
    raise SystemExit(1)


def run(cached, directory):
    raise SystemExit(subprocess.run([sys.executable, str(cached), directory]).returncode)


if len(sys.argv) != 2 or not sys.argv[1].strip():
    fail("usage: git-check bootstrap <absolute-selected-directory>")
directory = sys.argv[1]
cache = Path.home() / ".hermod" / "git-check" / VERSION / "git-check.py"

if cache.is_file():
    data = cache.read_bytes()
    if hashlib.sha256(data).hexdigest() == DIGEST:
        run(cache, directory)

try:
    with urllib.request.urlopen(URL, timeout=30) as response:
        data = response.read()
except Exception as exc:
    fail(f"git-check download failed: {exc}")
if hashlib.sha256(data).hexdigest() != DIGEST:
    fail("git-check digest mismatch; download not cached or executed")

cache.parent.mkdir(parents=True, exist_ok=True)
fd, temp_name = tempfile.mkstemp(dir=cache.parent, prefix=".git-check-", suffix=".part")
temp = Path(temp_name)
try:
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, cache)
except Exception as exc:
    temp.unlink(missing_ok=True)
    fail(f"git-check cache write failed: {exc}")

run(cache, directory)
```

2. **Use its output as the project set.** Successful stdout is exactly one nonempty JSON array of repository names, home first. Pass that array unchanged as the project set to the awakening. If the command exits non-zero, report each affected path printed on stderr and stop; do not call awakening with a partial array, and do not reconstruct the list by hand.

3. **Include every recorded submodule.** Discovery includes every recorded gitlink; the push-exclude policy governs pushing only and does not filter the project set.
