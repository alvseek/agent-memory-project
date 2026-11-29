+++
format_version = 2
id = "anchor-coding-memory"
kind = "procedure"
title = "Anchor Coding Memory"
description = "Install the universal and coding permanent layers as shared always-on instructions for Claude Code or OpenCode."
argument_name = "argument"
argument_description = "Optional harness: claude or opencode"
+++
# Anchor Coding Memory

On explicit invocation, install the universal and coding permanent layers into
one local file read by either coding harness. Use Munnin's `read_procedure("anchor-memory")`
and follow it to switch that same file back to universal memory.

## Arguments

`$ARGUMENTS`

Accept `claude` or `opencode`. If omitted, detect the current harness. Ask once if
the harness or intended local home is unclear. Install the pointer for the selected
harness only:

| Harness | Pointer target | Pointer |
|---|---|---|
| Claude Code | `~/.claude/CLAUDE.md` | `@~/.munnin/permanent-layer.md` |
| OpenCode | The existing `~/.config/opencode/opencode.json` or `opencode.jsonc` | `~/.munnin/permanent-layer.md` in `instructions` |

For OpenCode, use the one existing global config, or create `opencode.json` if
neither exists. If both exist, the installer leaves both untouched and reports
the pointer as ambiguous. If the harness uses a custom config location, stop
before installing.

## Procedure

1. **Confirm the workspace.** Use the existing Munnin and Hermod MCP connections
   for the same signed-in account on the same deployment. Verify the selected
   workspace is the intended one using Munnin's `list_tenants()` (the entry marked
   active must be non-revoked). Workspace selection is shared across the two
   services for that account; neither read takes a workspace, project, or agent
   argument. Stop if you cannot establish both connections are for that workspace.
   Do not switch the workspace as part of this procedure.
2. **Fetch both sources in parallel.** Call Munnin's `permanent_layer()` and
   Hermod's `coding_permanent_layer()` without arguments. If either call fails,
   is unavailable, or the result is missing or truncated, stop and name the
   failed source. Do not install from a single result or substitute an empty
   result. An actual empty `content` with its correct hash is valid. Recheck the
   active workspace before using the results; discard both if selection changed.
3. **Transfer the results without retyping.** Use the complete structured tool
   results, unwrapping any transport envelopes. Serialize them as a UTF-8 JSON
   object with `universal` and `coding` keys whose values are the respective
   `{version, hash, content, skipped}` objects. Use the client's data transfer
   facility or copy the serialized JSON verbatim to a private temporary input
   file. Keep content as data; never interpolate it into a command or normalize
   its whitespace or line endings. If exact transfer is unavailable, stop.
4. **Run the installer locally.** Download
   `[path-to-agent-memory-project]/templates/coding-anchor-installer.md` byte for
   byte from `GET /content/coding-anchor-installer` on the connected Hermod
   deployment's base URL (outside `/mcp`). This resource is Python source served
   under a `.md` name; save it as `coding-anchor-installer.py` in the private
   temporary directory. With Python 3.12+, run:

   ```text
   python coding-anchor-installer.py --harness <claude|opencode> --responses <input.json>
   ```

   The installer verifies both response shapes and each 12-character SHA-256
   prefix over the original UTF-8 bytes before touching the installation. It
   joins nonempty blocks with `\n\n`, universal first, and atomically replaces
   `~/.munnin/permanent-layer.md` with a `mode:coding` stamp and the full SHA-256
   of the combined body. It checks or repairs the selected pointer even when the
   anchor file is current. The other harness, if already pointed at that file,
   reads the same new mode.
5. **Report the actual result.** Include the anchor path and status, combined
   hash, pointer path and status, and skipped rules separately for Munnin and
   Hermod (or “none” for each). Exit `0` means both the anchor and pointer are
   ready; exit `1` means installation failed; exit `3` means the anchor is ready
   but the pointer could not be verified or installed. Report that last case as
   partial, with the exact pointer and reported error. Clean up the temporary
   download and response file.
