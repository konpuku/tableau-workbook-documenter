---
name: twbdoc-review
description: Pre-publish review of the workbook open in Tableau Studio. Summarises what changed since the saved version (or another base version), which problems were fixed, which remain, and writes publish notes and a Git commit message. Use when the user asks to "review" the workbook before publishing or sharing, asks "what changed?", or wants release notes, a change summary or a commit message for the workbook. Reads facts from twbdoc and never changes the workbook. Needs the twbdoc-ci skill (installed together with it).
---

# Pre-publish review with twbdoc

This skill turns twbdoc's facts about the open workbook into a short review the
user can paste into a publish description, a change log or a Git commit. It
only reads; it never changes the workbook.

All commands use the launcher of the twbdoc-ci skill, installed next to this one:

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd"
```

On macOS the launcher is `run_ci.sh` instead (written by
`dev/macos/install_skill.sh`). Run `"<this skill folder>/../twbdoc-ci/scripts/run_ci.sh"`
with the same arguments wherever this skill says `run_ci.cmd`.

Exit code 6 means the External Client API is not reachable (ask the user to turn
on Help > Settings & Performance > External Client API Access and restart
Tableau). Exit code 3, or the launcher missing, means the skills need
reinstalling with `install_skill.bat` in the twbdoc folder.

## 1. Collect the facts

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd" review
```

By default it compares the open workbook (unsaved edits included) with its saved
file. To compare with another version, such as the published copy or the last
version in Git, ask the user for that file and add `--base "<path>"`.

For a `.twbx` opened in Tableau Studio, Studio reports only a temporary unpacked
copy, so twbdoc does not know the saved file: the command still succeeds, but
prints a note mentioning `--location` and returns no base and no history. Ask
the user for the full path of the `.twbx` they opened (confirm any candidate the
note lists with the user) and run it again with `--location "<path>"`.

The JSON has:

- `changes[]`: `kind` (`added` / `removed` / `changed`), `category` (`calc`,
  `parameter`, `worksheet`, `dashboard`, `datasource`, `action`), `target` and
  `detail`. Empty when there is no base (`base_file` is null): a workbook that
  was never saved, or the saved file is the same as what is open.
- `findings`: `summary` (error / warning / info counts now), `base_summary` (in
  the base), `new` (introduced since the base), `resolved` (fixed since the base)
  and `remaining` (every finding now, with `severity`, `target`, `message`).
- `history[]`: the Live CI change history, when `live_ci.bat` has been running
  (each event has `at`, `changes`, `new` and `resolved`). Use it to describe the
  editing session when there is no base, or to add detail.

If you need more context, for example what a changed calculated field does now,
read the structure with `run_ci.cmd export` and the descriptions in the
documentation.

## 2. Write the review

Write in the language the user writes in, short and factual, in this order:

1. **Summary**: one or two sentences on what this change does for the reader of
   the workbook.
2. **Changes**: grouped by dashboards and sheets, calculated fields and
   parameters, data sources and actions. Use display names. Merge related items
   (a new calculated field and the sheet that now uses it) into one line.
3. **Fixed**: the `resolved` findings, in plain words.
4. **Remaining problems**: errors and warnings from `remaining` first, each with
   what it means for the people who use the workbook. Summarise info items in
   one line per rule. Point out anything in `new`: it was introduced by this
   change.
5. **Before publishing**: a short checklist drawn from the facts, for example
   unsaved edits, errors that should block publishing, an extract row limit,
   or unused fields that could confuse users.

Then offer a Git commit message: a subject line under 72 characters, a blank
line, and bullet points of the main changes.

Only report what the JSON shows. Do not guess why something changed; if the
reason matters, ask the user. If there are errors, say clearly that they should
be fixed before publishing and offer to start the twbdoc-ci skill to fix them.

Rules:

- Do not change the workbook, save it, or publish it.
- Do not write files unless the user asks; then save the review where they say.
