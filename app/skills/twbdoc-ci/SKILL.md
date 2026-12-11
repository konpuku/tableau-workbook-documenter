---
name: twbdoc-ci
description: Run twbdoc CI checks on the workbook open in Tableau Studio (unused calculated fields and parameters, unresolved references, invalid fields on sheets, duplicate formulas, default sheet names, placeholder calc names, uncommented complex formulas, extract row limits, inconsistent font sizes and fonts, naming conventions, hard-coded numbers, catalog differences). Before writing a new calculated field, looks it up in the project's catalog (twbdoc-catalog.json). Use after editing a workbook, when the user asks to "check", "lint", "CI", "review" or "clean up" the workbook, or before saving or publishing. Explains each finding, proposes a fix, and applies it only after the user approves (several comments, renames or hard-coded numbers together in one approval). Also answers questions about the open workbook's structure (where a field is used, what a calculated field depends on) from twbdoc's workbook export.
---

# twbdoc CI for the open workbook

This skill checks the workbook that is open right now (unsaved edits included)
with twbdoc, then helps the user fix what it finds. It never changes the
workbook without the user's explicit approval.

## 1. Run the check

Run this command file. It starts twbdoc with the Python that was found when the
skill was installed (often the Python bundled with twbdoc, so do not call
`python` yourself: it may not be on PATH). It reads the open workbook through the
Tableau External Client API and prints a JSON report:

```
"<this skill folder>\scripts\run_ci.cmd"
```

On macOS the command file is `scripts/run_ci.sh` instead (written by
`dev/macos/install_skill.sh`). Run `"<this skill folder>/scripts/run_ci.sh"`
with the same arguments wherever this skill says `run_ci.cmd`.

- Exit code 0 or 5 means the check ran (5 = there are errors). Read the JSON on stdout.
- Exit code 6 means the External Client API is not reachable: ask the user to turn on
  Help > Settings & Performance > External Client API Access and restart Tableau.
- Exit code 3, or `run_ci.cmd` missing or failing to start Python, means the skill
  needs reinstalling: ask the user to double-click `install_skill.bat` in the twbdoc
  folder again.

The report has `summary` (error / warning / info counts) and `findings`. Each
finding has `id`, `rule`, `severity`, `target`, `message`, `fix_hint` and
`fix_tools` (Tableau MCP tools that can help fix it).

If the user also runs `python -m twbdoc watch`, the same findings are on the
live dashboard at http://127.0.0.1:8765/ — mention it once if it helps.

## 2. Report

Give a short summary first: counts by severity, then the errors and warnings as a
list of `target — what is wrong — proposed fix`. Group info items into one line
each per rule unless the user asks for detail. Do not dump the raw JSON.

## 3. Propose and apply fixes (only with approval)

For each fix, say exactly what will change and ask the user to approve it. Apply
one approved fix at a time, then run the check again and confirm the finding is
gone (its `id` no longer appears). When there are several findings of the kinds
below, fix them together instead ("Fixing many findings at once").

### Changing an existing calculated field or parameter

`author-calc` always **creates a new** calculated field (with a new internal
name). Never use it to rename, comment or rewrite an existing field: the original
stays unchanged and a duplicate appears. To change an existing field:

1. `get-datasource-xml` for the data source that holds it (parameters are in the
   `Parameters` data source).
2. Find its `<column>` by the internal name or caption, and change only what was
   approved: the `caption` attribute (rename), the `formula` of its
   `<calculation>` (rewrite), or a `//` line at the top of the formula (comment).
   Keep the internal `name` unchanged so that references keep working.
3. Check a changed formula with `validate-calculated-field`.
4. Apply the edited XML with `apply-datasource`, then run the check again.

Use `author-calc` only to add a new calculated field, and `author-parameter` only
to add a new parameter.

### Writing a new calculated field: check the catalog first

A project can keep agreed definitions in a catalog (`twbdoc-catalog.json`) in the
workbook's folder or a folder above it. Before creating any calculated field with
`author-calc` (also when the user asks for a new metric outside a check), look for
an agreed definition by name and, once you have drafted it, by formula:

```
"<this skill folder>\scripts\run_ci.cmd" catalog find "<name or words>"
"<this skill folder>\scripts\run_ci.cmd" catalog find --formula "<formula with display names>"
```

- Exit code 2 with "not found" means the project has no catalog: continue as usual.
- `matches` lists entries, strongest first. Each has `match` (`name`, `synonym`,
  `formula`, `partial-name` or `definition`), `status`, `name`, `formula` and `id`.
- A `certified` match: use it. If the data source already has that field (for
  example a published data source), use the field. Otherwise create the
  calculated field with the catalog's `name` and `formula`, and tell the user it
  follows the catalog entry (`id`).
- A `candidate` or `draft` match: show it, say that it is not certified yet, and
  ask whether to use it.
- A `deprecated` match: do not use it; use the entry named in `replaced_by`.
- No match: write the calculation as usual. Afterwards look at the field's
  `promotion` in the `export` JSON (see below). If `promotable` is false, do not
  offer it for the catalog: tell the user the `blockers` (for example a table
  calculation or a parameter makes the value depend on the view) and keep it in
  the workbook. Otherwise offer to add it to the catalog as a candidate, and
  mention any `notes` (for example how filters apply to FIXED). Only after the
  user approves, write a draft file in a temporary folder:

  ```json
  {"entries": [{"id": "<short id>", "name": "<field name>", "kind": "metric",
    "definition": "<one sentence>", "formula": "<formula with display names>",
    "level": "<promotion.level>", "status": "candidate",
    "origins": [{"workbook": "<workbook file>", "field": "<internal name>"}]}]}
  ```

  and apply it with `"<this skill folder>\scripts\run_ci.cmd" catalog apply --draft "<draft file>"`.
  The result lists `added`, `updated`, `skipped_human` and `rejected` (for
  example `same-name:<id>` when another entry already uses that name: show that
  entry to the user instead). Exit code 2 can also mean the workbook has not been
  saved yet: ask the user to save it first.
- Never set `status` to `certified` or `deprecated` and never edit
  `twbdoc-catalog.json` directly. Certifying a definition belongs to people; the
  command rejects it from the skill.

### Comparing values before certification or promotion

When the user wants to check that a catalog metric gives the same values outside
Tableau (for example a warehouse metric that will replace the calculated field):

1. Agree with the user on one condition: the dimensions, filters and period (for
   example "November 2026, all regions"). Use the same condition on both sides.
2. Get the Tableau value of the calculated field under that condition with the
   Tableau MCP tools you have (for example `query-datasource`).
3. Get the other value from the user, or with a tool the user approves. Do not
   write to the warehouse.
4. Record it:
   `"<this skill folder>\scripts\run_ci.cmd" catalog verify <id> --tableau-value <n> --target-value <n> --condition "<condition>" --target "<what was compared>"`.
   Exit code 0 means the values matched; 5 means they did not (the record is
   saved either way). Report the difference, and for FIXED LOD expressions
   mention that filters may explain it (`promotion.notes`).

The record is evidence for the people who certify; it does not change `status`.
`catalog export --model <dbt model>` writes the certified metrics as dbt
Semantic Layer YAML for review in a pull request; skipped entries are listed
with the reason.

### Fixing many findings at once

Comments, names and hard-coded numbers can be fixed in one approval instead of
one finding at a time. Get the groups from:

```
"<this skill folder>\scripts\run_ci.cmd" fix-plan
```

It prints JSON with `batches`. Each item has the `finding_id`, the internal `name`,
the `display_name`, and for calculated fields the `datasource_name` (for
`get-datasource-xml`) and the `formula`:

- `batches.comments.items`: calculated fields with a long formula and no comment.
  Draft one `//` comment for each, from its formula and where it is used.
- `batches.naming.items`: names that break the team rule (`rule`, `message`,
  `fix_hint` quote it). `kind` says what it is: sheets and dashboards are renamed
  with `rename-sheet`; calculated fields and parameters by changing `caption`.
- `batches.magic_numbers`: one group per number (`value`) with every calculated
  field that compares against it (`calcs`), most-used first. Propose one
  parameter or named calculated field per group and the rewritten formulas.

Then:

1. Show the whole batch as one list (`display name — current → proposed`), and
   ask the user to approve it, or to drop or change single items. Apply only
   what they approve.
2. Apply it with as few changes as possible: for each data source, one
   `get-datasource-xml`, edit every approved `<column>` in it, check each changed
   formula with `validate-calculated-field`, then one `apply-datasource`. Sheets
   need one `rename-sheet` each. For a magic-number group, first create the
   parameter (`author-parameter`) or named calculated field (`author-calc`), then
   rewrite the formulas that use the number.
3. Run the check again and confirm that every `finding_id` of the batch is gone.
   Report any that remain and why (for example a formula that failed to validate).

If `validate-calculated-field` rejects a formula, leave that field unchanged,
apply the rest, and tell the user which one failed.

| rule | how to fix |
|---|---|
| `invalid-field` (error) | Find the sheet and shelf in the message. Replace the field or remove it with `remove-field` / `refine-worksheet`. |
| `broken-reference` | Use `search-workbook-fields` to find the intended field, check the new formula with `validate-calculated-field`, then rewrite the formula as described in "Changing an existing calculated field". |
| `unused-calc`, `unused-parameter` | The API cannot delete calculated fields or parameters. Confirm with `search-workbook-fields` that nothing uses it, then ask the user to delete it in the Data pane (right-click > Delete), or to keep it and add a comment explaining why. |
| `duplicate-formula` | Propose keeping one field. If Live CI is running, suggest the **Edit** tab of the Live CI pane: it merges them in one step (moves formulas and worksheets to the kept field and deletes the other) after the user previews and applies it. Otherwise repoint the formulas that use the others to it ("Changing an existing calculated field"), then ask the user to delete the others by hand. |
| `default-sheet-name` | Suggest a descriptive name based on the sheet's content (`get-sheet-info`), and rename with `rename-sheet` after approval. |
| `placeholder-calc-name` | Suggest a meaningful name from the formula and rename it ("Changing an existing calculated field"). |
| `uncommented-complex-calc` | Draft a `//` comment that explains the intent, show it, and add it as a `//` line at the top of the formula ("Changing an existing calculated field"). With several, use the `comments` batch ("Fixing many findings at once"). |
| `orphan-worksheet` | Ask whether it is a scratch sheet (hide or delete it with `delete-sheet`) or should be placed on a dashboard. |
| `extract-row-limit` | Ask the user to remove the row limit in Edit Extract. |
| `inconsistent-font-size` | The message names the sheet, the role (title, tooltip, axis title…) and the size to match. Confirm the difference is not intended (a KPI title may be bigger on purpose), then set that sheet's size with `format-worksheets`. For many sheets, propose the change for all of them at once and apply after one approval. |
| `naming-convention`, `naming-kind-mismatch` | The message quotes the team rule. Propose a new name that follows it (for a mismatch, say which part of the name no longer matches the formula), then rename it after approval: sheets with `rename-sheet`, calculated fields and parameters as in "Changing an existing calculated field". Renaming a calculated field does not break formulas that use it. With several, use the `naming` batch ("Fixing many findings at once"). |
| `naming-whitespace` | Propose the name without the extra spaces and rename after approval (with several, use the `naming` batch). |
| `magic-number` | Ask what the number means. If users should change it, propose a parameter (`author-parameter`); if it is fixed, a new named calculated field such as `Target Margin = 0.1` (`author-calc`). Then rewrite every formula that uses the same number to refer to it, as in "Changing an existing calculated field", after one approval: the `magic_numbers` batch lists them per number. For a year, propose a relative date such as `DATEDIFF('year', [Date], TODAY()) = 0` instead. If the number is intentional, offer to add it to `"magic_numbers": {"allow": [...]}` in `.twbdoc.json`. |
| `inconsistent-font-family` | Propose one spelling or one allowed font and list the sheets that change; apply with `format-worksheets` after approval. |
| `deep-dependency`, `comment-coverage`, `unused-datasource` | Informational: explain and suggest, do not change anything unless asked. |
| `catalog-not-using-certified` | The project's catalog (`twbdoc-catalog.json`) has a certified metric with the same formula. Ask whether the field means the same thing; if so, propose renaming it to the catalog name ("Changing an existing calculated field"). If it means something else, the formula should differ: ask the user. |
| `catalog-definition-conflict` | The field has the name of a catalog entry but a different formula. Show both formulas. Propose either matching the catalog formula or renaming the field if it is a different metric. Never edit the catalog itself: certified entries belong to people. |
| `catalog-matches-candidate` | Informational: the formula matches a catalog entry that is not certified yet. Ask whether it means the same; if so, offer to rename the field to the catalog name, and suggest asking the entry's `owner` to certify it. |
| `catalog-deprecated` | The catalog marks this metric as deprecated. Propose switching to the successor named in the message (repoint the formulas that use the field, as in "Changing an existing calculated field"), then ask the user to delete the old field by hand. |
| `a11y-color-vision`, `a11y-too-many-colors` | Accessibility (WCAG 2.2 AA). The message names the colour pairs that look alike and for which colour vision (protan / deutan / tritan). `export` lists each sheet's colour encodings (`color_encodings`). Propose Tableau's Color Blind palette, or colours that differ in lightness, or (too many colours) grouping the values; show the proposed colour for each value. Applying a palette is done by the user in Edit Colors > Assign Palette, so give the steps; you may add labels or shapes with your own tools after approval. |
| `a11y-color-only` | Accessibility (informational). The values are told apart by colour alone. Propose showing mark labels or putting the same field on Shape (for lines, add shapes); change the sheet only after approval. |
| `a11y-text-contrast`, `a11y-small-font` | Accessibility. The message gives the text colour, the background and the contrast ratio (4.5:1 needed, 3:1 for large text), or the font size below the minimum. Propose a darker colour or a larger size for that sheet and role, and apply it with `format-worksheets` after approval. For many sheets, propose the change once (Format > Workbook sets defaults for the whole workbook). Tooltip contrast is informational. |
| `a11y-filter-control` | Accessibility (informational). Tableau lists single-value / multiple-value lists and drop-downs as the WCAG-conformant filter controls. Explain this and ask the user to change the control type in the filter's menu if the dashboard must be accessible. |
| `a11y-hover-action` | Accessibility. Hover-only actions cannot be used with a keyboard or screen reader. Ask the user to change the action to run on Select (Dashboard > Actions), and to show key information in titles or labels as well. |
| `a11y-reading-order`, `a11y-dashboard-description`, `a11y-sheet-caption` | Accessibility (informational). Screen readers read dashboard objects in the order they were added, and use captions to learn what a view shows. Use the **twbdoc-a11y** skill to draft the dashboard description or caption, save the approved text to notes.json, and have the user write it from the Live CI Edit tab (**Fix in Edit** on the finding). Do not edit the workbook XML yourself. |
| `a11y-all-caps-title` | Accessibility (informational). Propose the same title in sentence or title case; the user changes it in the title editor. |

Rules:

- Never delete sheets, fields or data sources, and never rewrite formulas, without approval.
- Do not save the workbook unless the user asks.
- A user who wants to accept a finding permanently can add its `id` to
  `"ignore"` in a `.twbdoc.json` next to the workbook. Offer this when they say a
  finding is intentional.

## 4. Answer questions about the workbook

For questions such as "where is this field used?", "what does this calculated
field depend on?" or "what breaks if I change it?", read the structure of the
open workbook instead of guessing:

```
"<this skill folder>\scripts\run_ci.cmd" export
```

It prints JSON (exit codes as above: 6 = External Client API not reachable).
`schema_version` is 1. The parts to use:

- `calculated_fields[]`: `display_name`, `name` (internal), `formula` (with display
  names), `comment`, `depends_on` (direct), `depends_on_all` (everything it depends
  on, through other calculated fields), `referenced_by`, `used_in_worksheets`, `unused`,
  `promotion` (`level`: `row` / `aggregate` / `lod` / `table_calc`; `promotable`;
  `blockers` and `notes` with a `message` each).
- `datasources[].fields[]` and `parameters[]`: `used_in_worksheets` and `referenced_by`.
- `worksheets[]`: `fields` used, `filters`, `dashboards`; `dashboards[]`: `worksheets`;
  `actions[]`.

References are `{name, display_name, kind}` (kind is `field`, `calculated_field`,
`parameter` or `unknown`). Answer with display names, and say that the answer is
based on the workbook's current state (`workbook.unsaved` tells whether there are
unsaved edits). For "what breaks if I change X", list everything whose
`depends_on_all` contains X and the worksheets that use those.
