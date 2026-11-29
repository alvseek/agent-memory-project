+++
format_version = 2
id = "update-project-memory"
kind = "procedure"
title = "Update Project Memory"
description = "Save project context and a session handoff without committing or pushing."
+++
# Update Project Memory

Save what the next session needs. Leave Git staging, commits and pushes to the caller. When invoked directly, report the result here; during `/project-wrap-up`, run unattended and return the result for its final report.

## Choose where to file the episode

Use the repository this session mainly worked on, including uncommitted work. If several repositories were equally central, or none changed, use the session’s home project (the checkout where it started). Tag the other repositories involved.

@start component id="project-identity" ref="procedures/components/project-identity.md"
@end component

## Save project context

For each reusable project fact learned or corrected in this session, pass the fact, its repository and its scope to `/update-project-context`. Honor an explicit scope; otherwise use `agent` for role-specific facts and `shared` for project-wide facts or when in doubt. Save access instructions, never credential values. The writer decides whether to create, update or skip an entry.

If a decision is needed, ask on a direct call. During wrap-up, pass the unattended context to the writer, defer only the unresolved fact to **Needs review**, and continue.

## Save the handoff

Call Munnin’s `/update-memory` with the episode project and tags as context. Let it choose its review window and which memories qualify. Pass through whether this is an unattended wrap-up. For unfinished work, identify the checkout, relevant uncommitted paths, what was verified and the next step so the next session can resume there.

Report the project-context outcomes and Munnin’s result, including the episode, **Tech Debts** and **Next Steps**. List deferred decisions under **Needs review**. If a required write failed, report the update as incomplete and identify what remains unsaved.
