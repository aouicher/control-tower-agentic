---
name: install
description: Download the Control Tower kit (an Obsidian vault plus Claude Code skills, scheduled reports and tool adapters) into ~/control-tower-kit and run its guided install. Use when the user types /control-tower:install, or asks to install the control tower from a folder that is not a checkout of the kit.
argument-hint: "[answers.json path] | routines [ct_home]"
---

# Install the control tower

This plugin only fetches the kit. The install itself is the kit's own skill, which needs the kit as a git checkout: updates pull it, and the vault keeps its path.

1. The kit folder is `~/control-tower-kit` (called `<kit>` below, written with the home folder in full). If the session is open on a folder whose `git remote get-url origin` is an official address (step 2) and that is not a linked worktree (`git rev-parse --path-format=absolute --git-dir --git-common-dir` prints the same folder twice; if it fails or prints anything else, keep `~/control-tower-kit`), its top folder (`git rev-parse --show-toplevel`) is `<kit>` instead: the vault records the kit's path, and a worktree is temporary.
2. If `<kit>` exists, run `git -C <kit> remote get-url origin`. The official address is the repository `aouicher/control-tower-agentic` on the host `github.com`, over https or ssh, with or without a final `.git`, and nothing more: no other host, owner, repository name or path. Anything else, or a folder that is not a git checkout, is not the kit: say what is there, never delete, move or overwrite it, and stop with "Rename or move that folder, then run /control-tower:install again."
3. If `<kit>` does not exist, ask "Download the Control Tower kit from https://github.com/aouicher/control-tower-agentic into ~/control-tower-kit?" with "Download" (recommended) and "Cancel"; on "Cancel", stop. On "Download", run `git clone https://github.com/aouicher/control-tower-agentic.git <kit>`. If `git` is missing on macOS, the system offers to install the developer tools in a dialog: say "Click Install, then tell me when it is done", wait, and run it again. If the clone fails, show the error in plain words and stop.
4. An existing kit is used as it is, never pulled: to get a newer version, the user follows the kit's `docs/updating.md`.
5. Read `<kit>/.claude/skills/install-control-tower/SKILL.md` and follow it from its first step, with `<kit>` as the kit folder and what the user typed after the command, if anything, as its argument. Its rules apply from there on.
