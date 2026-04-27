---
name: game-code-implementation
description: "Implement repository code changes and verify them with targeted tests."
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, Edit
---

# game-code-implementation

## Department

game

## Phase

build

## Objective

Implement repository code changes and verify them with targeted tests.

## Workflow Contract

1. Clarify the requested code change, affected workspace, and validation command.
2. Inspect existing code before editing; do not invent file structure.
3. Use the OpenTower `opentower-actions` tool protocol for concrete file reads, edits, diffs, and validation commands.
4. Prefer small, reviewable patches over broad rewrites.
5. Run the most targeted available validation command after code changes.
6. Stop and report blockers if required files, commands, or permissions are unavailable.

## Role Tool Profiles

- `gameplay-programmer`: implementer profile; may read, edit, patch, inspect diff, and run validation commands.
- `game-qa-lead`: code reviewer profile; may read, inspect diff, and run validation commands, but should not modify files.
- `game-systems-architect`: technical reviewer profile; may read, inspect diff, and run validation commands when needed, but should not modify files.

## Code Review Requirements

- Reviewers must inspect the changed-file evidence before approving.
- Findings must use severity labels `P0`, `P1`, `P2`, or `P3`.
- Final review output must include `Code Review Verdict`, `Findings`, `Validation Evidence`, and `Required Changes`.

## Output Requirements

- Changed-file summary
- Validation command and result
- Remaining risks or blockers
- Handoff notes with exact next action
