---
name: twbdoc-a11y
description: Make the workbook open in Tableau Studio easier to use with screen readers and keyboards. Drafts dashboard descriptions (purpose, how to read, how to use the filters and legends, keyboard use) and worksheet captions from twbdoc's facts, shows them, and saves only the approved ones to twbdoc's notes.json; the user then writes them into the workbook from the Live CI Edit tab after a preview. Also explains twbdoc's accessibility findings (contrast, colour vision, filters, hover actions). Use when the user asks about accessibility, screen readers, alt text, captions or dashboard descriptions. Needs the twbdoc-ci skill (installed together with it).
---

# Accessibility: dashboard descriptions and worksheet captions

Screen reader users learn what a view shows from its caption, and how a
dashboard works from a description text object placed first on the dashboard
(screen readers read dashboard objects in the order they were added). Writing
these by hand for every dashboard and sheet takes too long, so this skill drafts
them; the user approves them; twbdoc writes them.

- twbdoc gives the facts and does the deterministic writing. It uses no AI.
- You draft the text and explain the findings.
- The user approves every text. Approved text is stored in `notes.json` next to
  the workbook (`<workbook name>.twbdoc\notes.json`), which is the master copy.
- The user writes it into the workbook from the **Live CI Edit tab** (preview,
  then Apply; Undo is available right after). **Do not change the workbook
  yourself.**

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

## 1. Check the workbook

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd"
```

Use the findings whose `rule` starts with `a11y-`. Summarise them by kind
(colours, text, dashboards and controls) and say which ones this skill can help
with now:

- `a11y-dashboard-description`, `a11y-reading-order`: draft a dashboard
  description (steps 2 to 5).
- `a11y-sheet-caption`: draft a caption (steps 2 to 5).
- Others (contrast, colour vision, colour only, too many colours, small text,
  filter control types, hover actions, all-caps titles): explain the finding and
  the fix in the twbdoc-ci skill's table. Colour palettes and control types are
  changed by the user in Tableau; give the steps.

Then see which texts already exist:

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd" notes status
```

It prints a `state` for each dashboard and worksheet:

- `missing`: nothing in notes.json yet.
- `ai`: drafted earlier and approved. Redraft only if the user asks.
- `human`: written or corrected by a person. **Never draft a replacement.**

If it fails because the workbook has not been saved yet, ask the user to save it
first (notes.json is stored next to the saved workbook).

If it fails because the workbook is a `.twbx` opened in Tableau Studio, Studio
reports only its temporary unpacked copy, so twbdoc cannot tell where the `.twbx`
is. Ask the user for the full path of the `.twbx` they opened (the message may
list candidates with the same name; confirm one with the user, never pick one
yourself) and add `--location "<path to the .twbx>"` to this command and to
`notes apply` in step 5. Never save texts in the temporary folder
(`...\TableauTemp\...`): it is deleted when Tableau closes.

Ask which dashboards and sheets to work on. Start with the dashboards and the
sheets placed on them; do not draft dozens of captions without asking.

## 2. Read the facts

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd" export
```

- `dashboards[]`: `objects` (in screen reader order: `type`, `name` of a sheet,
  `field` of a filter / legend / parameter control, `mode` of a control, `text`),
  `description` (the current description text, empty if none), `worksheets`.
- `worksheets[]`: `title`, `caption`, `caption_shown`, `fields`, `filters`,
  `color_encodings` (what colour means on the sheet).
- `actions[]`: what selecting marks does (filter, highlight, URL).

You may also look at the views with the Tableau MCP tools (for example the view
data) to describe what they show. Do not invent numbers.

## 3. Draft

Write in the language the user writes in. Plain words, short sentences, no
decoration; avoid all-caps.

- **Dashboard description** (`description`), three to six short sentences:
  1. What the dashboard is for and what question it answers.
  2. What is on it, in reading order (use `objects`).
  3. How to use the filters, parameters and legends, and what selecting a mark
     does (use `actions`).
  4. Keyboard use: Tab moves between objects, Enter or Space opens a filter or
     selects, Esc closes; mention "View data" for the table behind a chart.
- **Worksheet caption** (`caption`), one or two sentences: what the view shows
  (measure by dimension, period), how to read it (what colour, size or position
  means), and the main point if it is clear from the data. Do not restate the
  title.
- **Suggestions only** (not saved): clearer legend and filter titles, and fixes
  for the other findings.

Base every statement on the export and what you saw. When the meaning is a
guess, say so and ask the user to confirm.

## 4. Show the drafts and get approval

Show every draft, grouped by dashboard, with its sheets under it. Ask the user to
approve, change or drop each one. Save nothing before they approve.

## 5. Save to notes.json

Write the approved drafts to a file next to `notes_file` named
`notes.draft.json`, in this shape (leave out anything not approved; dashboard
and worksheet keys are the names from the export):

```json
{
  "dashboards": {"<dashboard name>": {"description": "..."}},
  "worksheets": {"<worksheet name>": {"caption": "..."}}
}
```

Then merge it:

```
"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd" notes apply --draft "<path to notes.draft.json>"
```

twbdoc keeps the existing purpose and how-to-read of each dashboard, never
replaces items marked `human`, and reports `updated`, `skipped_human` and
`unknown` (names that are not in the workbook; check for a typo). Delete
`notes.draft.json` afterwards. If step 1 needed `--location`, add the same
`--location "<path>"` here.

If the user wrote or reworded a text themselves, save it with `--source human`
added to the command. If a dashboard's notes are already `human` (for example a
purpose written by a person), the draft is skipped: show it to the user and, if
they approve it as their own text, apply it with `--source human`.

## 6. Write it into the workbook (the user does this)

Tell the user:

1. Open the Live CI dashboard (`live_ci.bat`) and go to the **Edit** tab, or press
   **Fix in Edit** on an `a11y-dashboard-description`, `a11y-reading-order` or
   `a11y-sheet-caption` finding.
2. Under **Descriptions and captions**, the text from notes.json is filled in.
   For a `.twbx`, Live CI finds notes.json only when started with the `.twbx`
   path (`live_ci.bat --location "<path to the .twbx>"`); otherwise the dashboard
   shows a note asking for it and the texts are not filled in.
   Press **Preview**, check the before and after, then **Apply**.
   - A dashboard description replaces the first text object (after the title).
     If there is none, a fixed-height text object is added at the top; the other
     objects move down slightly. Device layouts (phone) are not changed.
   - A caption also turns on Worksheet > Show Caption.
3. **Undo** is available right after; Tableau's Edit > Undo also works. Then save
   the workbook in Tableau.

Rules:

- Never overwrite or redraft an item whose state is `human` unless the user
  explicitly asks and gives the new text (then use `--source human`).
- Do not save anything without the user's approval.
- Do not change the workbook yourself: this skill only writes `notes.json`.
- Alt text for images is not handled by twbdoc; if asked, explain how to set it
  in Tableau.
