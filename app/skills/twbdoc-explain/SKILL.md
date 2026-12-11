---
name: twbdoc-explain
description: Write plain-language descriptions for the workbook open in Tableau Studio (what the workbook and each dashboard are for and how to read them, what each calculated field means, a glossary of business terms) and save them to twbdoc's notes.json so they appear in the generated documentation. Use when the user asks to "explain", "describe", "document" or "write descriptions for" the workbook, dashboards or calculated fields, or to refresh descriptions that are out of date. Shows the drafts and saves them only after the user approves. Needs the twbdoc-ci skill (installed together with it).
---

# Descriptions for the twbdoc documentation

twbdoc's documentation lists the facts of a workbook (fields, formulas, where each
is used). This skill adds what the XML cannot say: what the workbook and its
dashboards are for, how to read them, and what each calculated field means. The
descriptions are saved in `notes.json` next to the workbook
(`<workbook name>.twbdoc\notes.json`), and the documentation shows them marked as
"AI-written description" so that readers know to review them.

All commands below use the launcher of the twbdoc-ci skill, which is installed
next to this skill:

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

## 1. See what needs a description

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd" notes status
```

It prints JSON with `notes_file` and a `state` for the workbook, each dashboard
and each calculated field:

- `missing`: no description yet.
- `stale`: the formula changed after the description was written.
- `ai`: written by AI earlier. Rewrite only if the user asks.
- `human`: written or corrected by a person. **Never draft a replacement** for
  these, and do not include them in the draft.

If it fails because the workbook has not been saved yet, ask the user to save it
first (the descriptions are stored next to the saved workbook).

If it fails because the workbook is a `.twbx` opened in Tableau Studio, Studio
reports only its temporary unpacked copy, so twbdoc cannot tell where the `.twbx`
is. Ask the user for the full path of the `.twbx` they opened (the message may
list candidates with the same name; confirm one with the user, never pick one
yourself) and add `--location "<path to the .twbx>"` to this command and to
`notes apply` in step 5. Never save descriptions in the temporary folder
(`...\TableauTemp\...`): it is deleted when Tableau closes.

Tell the user how many items are missing or stale and ask which to describe
(everything, only dashboards, only some calculated fields). Do not describe
dozens of fields without asking.

## 2. Read the facts

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd" export
```

Use `calculated_fields[]` (`name`, `display_name`, `formula`, `comment`,
`depends_on`, `referenced_by`, `used_in_worksheets`), `dashboards[]`
(`worksheets`), `worksheets[]` (`fields`, `filters`) and `parameters[]`. You may
also look at the dashboards with the Tableau MCP tools to understand them better.

## 3. Draft the descriptions

Write in the language the user writes in. Keep each description short and
concrete:

- Workbook `purpose`: one to three sentences on what questions it answers. It also
  opens the "Summary for Handover and Support Requests" at the top of the
  documentation, so write it for someone who has never seen the workbook.
- Dashboard `purpose` (what it is for, who uses it) and `how_to_read` (what to look
  at first, what the colours and filters mean, which actions are available).
- Calculated field `description`: what the result means in business terms, its
  unit or values, and anything surprising (a fixed level of detail, a hard-coded
  number, how nulls are treated). Do not just restate the formula.
- `glossary`: business terms and abbreviations that appear in field names.

Base every statement on the export and what you saw. When the business meaning is
a guess, say so in the draft and ask the user to confirm instead of presenting it
as fact.

## 4. Show the drafts and get approval

Show every draft to the user, grouped by dashboard and calculated field, and ask
them to approve, change or drop each one. Save nothing before they approve.

## 5. Save

Write the approved drafts to a file next to `notes_file` (from step 1) named
`notes.draft.json`, in this shape (keys of `calculated_fields` are the internal
`name` from the export; leave out anything not approved):

```json
{
  "workbook": {"purpose": "..."},
  "dashboards": {"<dashboard name>": {"purpose": "...", "how_to_read": "..."}},
  "calculated_fields": {"<internal name>": {"description": "..."}},
  "glossary": [{"term": "...", "definition": "..."}]
}
```

Then merge it:

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd" notes apply --draft "<path to notes.draft.json>"
```

twbdoc adds the formula hashes, keeps every description marked `human`, and
reports `updated`, `skipped_human` and `unknown` (names that are not in the
workbook; check for a typo). Delete `notes.draft.json` afterwards. If step 1
needed `--location`, add the same `--location "<path>"` here.

If the user wrote or dictated a description themselves (not your wording), save
it with `--source human` added to the command, so that later drafts never
replace it. A user who corrects `notes.json` by hand should change that item's
`"source"` to `"human"`; mention this once.

## 6. Tell the user where it shows

The descriptions appear the next time the documentation is generated
(`generate_doc.bat`), and in the Live CI dashboard's documentation tab within a
few seconds if `live_ci.bat` is running. For a `.twbx` opened in Tableau Studio,
Live CI reads them only when started with the `.twbx` path
(`live_ci.bat --location "<path to the .twbx>"`); otherwise its dashboard shows a
note asking for it.

Rules:

- Never overwrite or redraft an item whose state is `human` unless the user
  explicitly asks and gives the new text (then use `--source human`).
- Do not save anything without the user's approval.
- Do not change the workbook itself: this skill only writes `notes.json`.
