+++
format_version = 2
id = "pull-project"
kind = "procedure"
title = "Pull Project Files"
description = "Pull the latest changes from the remote for the current working project repository."
argument_name = "argument"
argument_description = "Input text in the format described by this procedure's Arguments section"
+++
# Pull Project Files

Pull the latest changes from the remote for the current working project repository.

## Arguments

`$ARGUMENTS`

- `/pull-project` → Pull latest changes from remote

---

## Procedure

### Step 1: Pull

1. Run `git pull` in the current working directory 
2. Run `git submodule update --init --recursive` to check out every submodule, at every level, at the commit the parent repository records, initializing any that are missing.
3. Report result to user: "Project pulled: [result summary]"

If either command fails (e.g., a merge conflict, or local changes in a submodule that the checkout would overwrite), report the error and stop.

---
