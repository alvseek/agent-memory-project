# Storage Backend — Markdown (git tree)

Concrete storage mechanics for the **native markdown-over-git** world. Each `## [procedure]` section defines the `§ op`s that procedure references. See the [seam contract](README.md).

> **Paths** resolve through the [HOME contract component](../../components/home-contract.md): `CONTEXT_DIR` and `KNOWLEDGE_DIR` (central by default, a localized project's values otherwise). Where an op names a central path, read it as the resolved HOME value — identical for non-localized projects, in-project for localized ones.

---

## update-project-context

@start region id="ensure-project-context-directory"
Use `CONTEXT_DIR` for shared entries and `KNOWLEDGE_DIR` for agent entries. Create the destination directory if it does not exist.
@end region

@start region id="find-project-context-entry"
Use `context-index.md` in the selected directory to shortlist by name and description. Check the entry files as well if the index is missing or incomplete; exclude the index itself. Read each plausible file and keep its path for an update. For a new entry, use an unused filename; never overwrite a different entry with the same name.
@end region

@start region id="create-context-entry"
Read the [Project Context Template]([path-to-agent-memory-project]/templates/project-context-template.md).

Write the filled Markdown file header followed by the entry body to a new `[theme].md` in the selected directory (`CONTEXT_DIR` for shared, `KNOWLEDGE_DIR` for agent). Do not include the template version line or overwrite an existing file.
@end region

@start region id="edit-context-entry"
Save the changes to the same file. Its modification time records the edit; do not maintain an `updated` frontmatter field. If an older entry has that field, remove it when editing the file.
@end region

@start region id="check-entry-size"
Count the lines in the saved file. At 1,000 lines or fewer, keep it as one entry. Above 1,000 lines, split it by topic into files within the limit, each with its own header and tags. Verify the new files before removing the original.
@end region

@start region id="finish-index"
In the selected scope’s `context-index.md`, add or update one line per saved file. If you split an entry, replace its old line with the new ones. Create a missing index with the heading `# [project-name] Project Context`. Use the description and tags from each file:

```
- [theme.md](theme.md) — description (tags: tag1, tag2, tag3)
```
@end region

## load-project-context

@start region id="load-project-context"
### § list-context-entries

Read the shared index (`CONTEXT_DIR/context-index.md`) and scan the agent layer (`KNOWLEDGE_DIR` project subfolders, excluding `research/`) for its `context-index.md`. Parse each entry together with its scope marker (`[shared]` / `[agent]`). A missing or empty layer is skipped silently.

### § read-context-entry

Read the selected entry file(s) from their source-layer path:

- Shared: `[AGENT-MEMORY-PATH]/shared-memory/[project]/context/[theme].md`
- Agent: `[AGENT-MEMORY-PATH]/agent-[domain]/knowledge-base/[project]/[theme].md`

---
@end region

## map-orientation

@start region id="map-orientation"
### § map-exists

Test whether `MAP_PATH` exists (the resolved HOME value). A localized project whose `MAP_PATH` is missing is caught by `agent-memory-local`'s reachability guard.

### § ensure-context-dir

`mkdir -p [CONTEXT_DIR]` (the resolved HOME `CONTEXT_DIR`).

### § read-map

Read `MAP_PATH` with the Read tool.

### § write-map

Write the map back to `MAP_PATH`.

### § create-map

Write `MAP_PATH` **with the structure the template shows** — the fenced block below the template's `template_version` line — then populate its frontmatter (`project`, `description`, `created`, `last_full_scan`), replace the example entries with the project's real artifacts, and delete the Customization Notes section.

> **The template's `template_version` line sits outside that block,** so a map written from the block never carries it.

---
@end region

## awaken-coder

@start region id="resolve-project-set"
Run `/git-check` passing the current full directory as its argument and use its result unchanged as the project list for the local memory lookup below. This backend does not invoke `awaken_coder`. If `/git-check` fails, report each affected path and do not load memory with a partial list.
@end region

@start region id="load-awakening"
Read the coding reasoning file, the shared and agent project context indexes, the newest indexed episode of the home project and the newest of the whole project set, and each available orientation map as directed below. Neither `--bodies` nor `--index` changes anything on this backend: its rule files are read whole, so there is no index to load.
@end region

@start region id="load-coding-reasoning"
   Read `[AGENT-MEMORY-PATH]/shared-memory/coding-reasoning-memory.md` into your own context. If the file is missing, skip this step.
@end region

@start region id="load-context-indexes"
   Read the shared index (`CONTEXT_DIR/context-index.md`) and the agent index (`KNOWLEDGE_DIR/context-index.md`) at their resolved HOME paths. Skip missing indexes.
@end region

@start region id="load-maps"
   Read `MAP_PATH` for the home project and `[AGENT-MEMORY-PATH]/shared-memory/[project]/context/orientation-map.md` for each related project. Skip missing files.
@end region

@start region id="check-fleet-roster"
   Check whether `[AGENT-MEMORY-PATH]/shared-memory/[project]/fleet-agents.md` exists.
@end region

@start region id="load-task-workflow"
   Find `task-workflow` in `CONTEXT_DIR/context-index.md`. For a single match, read `CONTEXT_DIR/task-workflow.md`.
@end region

@start region id="select-project-episode"
     Read the `# Recent Context Episodes` section of `[AGENT-MEMORY-PATH]/agent-[domain]/agent-memory-index.md`. In newest-first order, match each candidate’s `project` frontmatter to the project set. Read at most two bodies from `[AGENT-MEMORY-PATH]/agent-[domain]/episodes/[filename]`: the newest episode of the home project, and the newest episode of any project in the set when that is a different file. With no home episode, the set’s newest is the only body. Leave the other related projects’ episodes unread: the index already names them, and one is read only when the work touches that repository.
@end region

## update-coding-reasoning

@start region id="update-coding-reasoning"
### § read-coding-lane

Read `[AGENT-MEMORY-PATH]/shared-memory/coding-reasoning-memory.md` into your own context (silently skip if missing). For comparison only, read the domain reasoning section of `[AGENT-MEMORY-PATH]/agent-[domain]/agent-core-memory.md` and `shared-memory/core-reasoning-memory.md` under the same memory root. Reuse unchanged text from awakening. Identify coding candidates by their UUID.

### § save

- **Add:** Read `[AGENT-MEMORY-PATH]/control-files/procedures/memory/resources/reasoning-pattern-template.md`. Generate a new UUID (`uuidgen` or PowerShell `[guid]::NewGuid()`) for the rule's UUID line, and append the completed rule as a level-3 (`###`) block to `[AGENT-MEMORY-PATH]/shared-memory/coding-reasoning-memory.md`, under an existing `## ` grouping. Transfer it with `copy-lines.sh` rather than retyping it, so the bytes arrive exactly.
- **Refine:** Find the existing rule by UUID in `coding-reasoning-memory.md` and edit that block in place. Keep its UUID and the surrounding rules unchanged.
- **Merge:** Save the survivor in place and read it back against the original cases. Copy each redundant block verbatim to `archive/reasoning/<uuid>.md` beside `coding-reasoning-memory.md` (create the directories if needed). Verify the copy and confirm the active block still matches before removing only that block. If an archive copy already exists, reuse it only if identical; otherwise stop and report the conflict. On retry, check both locations and the survivor before resuming.
@end region

## project-wrap-up

@start region id="project-wrap-up"
Run `/push-all <mode>` to capture files written after Step 1. Include the agent-memory repository in the push report and use the results from both pushes.
@end region
