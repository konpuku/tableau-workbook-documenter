# twb_doc_generator — Tableau Workbook Documentation Generator

*[日本語](README.md)*

Analyses a Tableau workbook (.twbx / .twb) and generates documentation
(HTML / Markdown) automatically.

- **Fully local**: no generative AI, no internet connection and no third-party
  libraries (Python standard library only). Only the Agent edition's Tableau Agent
  integration uses generative AI (see below)
- **Built for corporate Windows environments**: runs with just bat / PowerShell /
  Python, and can be distributed with Python bundled for PCs without it
- **Japanese / English**: the output language is detected from the environment,
  and the terminology follows the official Tableau Help wording

## Which edition to use

There are two distribution zips. The documentation, CI checks and Live CI are the same in
both; the only difference is the Tableau Agent integration.

| | Standalone (`standalone`) | Agent (`agent`) |
| --- | --- | --- |
| For | Everyone (no Tableau Studio needed) | Users of Tableau Studio and the Tableau Agent (see the requirements below) |
| Generative AI | Not used (nothing is sent anywhere) | Uses the Tableau Agent's AI (twbdoc itself does not) |
| Contents | `generate_doc.bat` (documentation), `live_ci.bat` (Live CI) | Standalone + `install_skill.bat` (Tableau Agent skill) |
| Live CI | Watches saved files (and unsaved edits when Tableau Studio is available) | Same, plus a side pane in Tableau Studio |

If unsure, use the standalone edition. With the Agent edition, the skill passes workbook
content (formulas, field names and so on) to Tableau's generative AI through the Tableau
Agent. **Check that your organisation allows the Tableau Agent before using it.**

### Requirements for the Agent edition

According to Tableau's help ([Use Tableau Agent for Tableau Studio](https://help.tableau.com/current/pro/desktop/en-us/tableau-studio-agent.htm)), the Tableau
Agent in Tableau Studio needs:

- Tableau Desktop 2026.3.1 or later, with Tableau Studio active
- A site to sign in to: Tableau Cloud (Tableau+, Tableau Cloud+ or a new site trial), or Tableau
  Server+ 2026.3 or later, with a Creator site role or higher
- The "Tableau Agent in Authoring" setting (for Tableau Studio) turned on under AI in Tableau
  by a site administrator
- Accepting the Anthropic EULA on first use

How data sent to the generative AI is handled ([AI in Tableau data](https://help.tableau.com/current/tableau/en-us/tableau_gai_data.htm),
[AI in Tableau and Trust](https://help.tableau.com/current/tableau/en-us/tableau_gai_einstein_trust.htm)):

- The Tableau Agent sends the chat, data source metadata (including formulas), workbook content
  and tool results to the model. **The twbdoc output that a skill runs (formulas, field names,
  findings) goes as a tool result too.** twbdoc itself never sends anything out.
- On Tableau Cloud, the Einstein Trust Layer masks personal data, and the LLM provider neither
  keeps the data nor trains on it.
- On Tableau Server, requests go directly to the LLM your organisation connected, outside the
  Einstein Trust Layer, under your organisation's agreement with the provider.

## Requirements

- Windows 10/11
- Python 3.10 or later — **PCs without Python can still run it** if you use the
  bundled Python (see below)

## Usage

### 1. Drag and drop (recommended)

Drag a `.twbx` or `.twb` file onto **`generate_doc.bat`**.
The following is created next to the input file (`yyyymmdd` is the run date):

```text
<name>_Documentation_yyyymmdd\
├── <name>_Documentation.html   # open this in a browser (diagrams, links, tooltips)
├── <name>_Documentation.md     # Markdown version (for VS Code / GitHub)
└── images\
    ├── <dashboard>.png          # preview image (thumbnail stored in the workbook)
    └── layout_<dashboard>.svg   # layout diagram (positions and sizes reproduced)
```

**The HTML version opens in any browser**, so Mermaid diagrams, images, table of
contents links and formula tooltips all work without VS Code (mermaid.js is
bundled, everything works offline). Images are embedded in the HTML, so the
single HTML file can be shared on its own.

The documentation and the Live CI page use the [modest-ui](https://www.npmjs.com/package/mdst-ui)
design system (black and white, square corners, 1px lines); its CSS is bundled with the tool.
Pick a theme with "Theme" at the top right. The browser remembers the choice, shared by the
Live CI page and the documentation.

| Theme | Look |
|---|---|
| Match OS (default) | Light or dark, following the Windows setting |
| Light | Black on white |
| Dark | White on dark grey |
| Digital Agency | Colours and rounded corners of the [Digital Agency Design System](https://design.digital.go.jp/) of Japan (the look up to v0.11) |

Text uses BIZ UDPGothic (installed with Windows) and falls back to the OS Japanese typeface.
No web fonts are loaded, so pages look the same offline. Layout diagrams are images and always
use the light colours. The theme picker is hidden when printing.

Set the default theme and colours in the `theme` section of `.twbdoc.json` (for team colours):

```json
{
  "theme": {
    "default": "light",
    "tokens": { "mdst-radius": "4px" },
    "light": { "twb-color-accent": "#0017c1" },
    "dark": { "twb-color-accent": "#9db7f9" }
  }
}
```

- `default`: the theme shown first (`auto` / `light` / `dark` / `dads`). A theme the reader picked wins.
- `tokens`: overrides for every theme. `light` / `dark` / `dads`: overrides for that theme only.
- Tokens: `mdst-color-fg` (text), `mdst-color-bg` (background), `mdst-color-border`,
  `mdst-color-muted` (secondary text), `mdst-color-subtle` (soft fill), `mdst-color-focus`,
  `mdst-color-danger` / `-warning` / `-success` / `-info` (severity), `twb-color-accent` (selection,
  primary button), `twb-color-new`, `twb-color-link` / `twb-color-link-visited`, `mdst-radius`,
  `mdst-font-sans` / `mdst-font-mono`. Values may only be colours, lengths and typeface names.
- Keep a contrast of 4.5:1 or more between text colours and the background.

### 2. Double-click (batch)

Double-click `generate_doc.bat` to process every `.twbx` / `.twb` in that folder
and its parent folder.

### 3. Command line

```powershell
cd twb_doc_generator\app
python -m twbdoc "C:\path\to\workbook.twbx"
python -m twbdoc book1.twbx book2.twb --output C:\docs   # several files, custom output
python -m twbdoc book.twbx --lang en                     # force English
python -m twbdoc book.twbx --no-sample                   # skip reading sample values
```

Exit codes: `0` success / `1` parse error / `2` input error /
`3` Python not found (bat/ps1) / `4` the bundled Python's standard library
cannot be loaded (see "File encryption software" below).

## Output language

The language is detected from the Windows display language (Japanese on a
Japanese system, English otherwise). To override it:

```powershell
python -m twbdoc book.twbx --lang en
$env:TWBDOC_LANG = 'en'    # environment variable (also applies to the bat/ps1 messages)
```

Folder and file names are always in English so that they are safe on any system.

## Distributing to PCs without Python

### Option 1: download a prebuilt zip (easiest)

Download a bundled zip from
[Releases](https://github.com/konpuku/tableau-workbook-documenter/releases),
extract it and distribute it. Users need no installation and no admin rights.
Each zip contains `generate_doc.bat` (documentation) and `live_ci.bat` (Live CI); the Agent
edition also contains `install_skill.bat` (installs the Tableau Agent skill). See "Which
edition to use".

| Asset | Contents | Size |
| --- | --- | --- |
| `...-standalone-with-python-win64.zip` | Standalone, Python only | approx. 13MB |
| `...-standalone-with-python-hyperapi-win64.zip` | Standalone, Python + tableauhyperapi (sample values from .hyper extracts) | approx. 84MB |
| `...-agent-with-python-win64.zip` | Agent edition, Python only | approx. 13MB |
| `...-agent-with-python-hyperapi-win64.zip` | Agent edition, Python + tableauhyperapi | approx. 84MB |

### Option 2: set it up yourself

Run this once on a PC with internet access; an installation-free Python
(the python.org embeddable package) is placed in `app\python`:

```powershell
cd twb_doc_generator\app
.\setup_python.ps1                  # Python only
.\setup_python.ps1 -WithHyperApi    # + sample values from .hyper (approx. +225MB)
```

Then simply copy the whole tool folder. To build a zip yourself, run
`.\build_distribution.ps1 [-Edition Standalone|Agent] [-WithHyperApi]` and it is written
to `dist\` (the default edition is standalone).

Redistribution is permitted in both cases (Python is under the PSF License,
tableauhyperapi under Apache-2.0).

### File encryption software

If corporate data-loss-prevention software encrypts `.zip` or `.txt` files, the
bundled Python may fail to start with
`Fatal Python error: Failed to import encodings module`.

To avoid this, the bundled Python contains no file types that such tools
typically target:

- the standard library is extracted into `python\Lib\` instead of `pythonXXX.zip`
- licence and metadata `.txt` files are renamed to `.dat` (still plain text)

If it still fails (exit code `4`), `.pyc` or `.dll` files may also be encrypted.
**Ask your IT administrator to exclude the tool folder from encryption/DRM.**

## Live CI: check workbooks while you edit them in Tableau Studio

`python -m twbdoc watch` reads the workbook open in **Tableau Studio** (Tableau Desktop
2026.3.1+) every few seconds, **without saving**, and keeps the documentation and CI
findings up to date on a local dashboard at http://127.0.0.1:8765/. It follows edits made
by people and by the Tableau Agent alike. Turn on **Help > Settings & Performance >
External Client API Access** and restart Tableau first, then double-click `live_ci.bat`.
If Tableau Studio is not reachable (Tableau Studio is not available, or the API is off), `live_ci.bat`
asks you to choose a saved workbook and watches that file instead, updating each time you
save. You can also drop a `.twbx` / `.twb` on `live_ci.bat`. `python -m twbdoc studio-status`
reports whether Tableau Studio is reachable (exit code 0, or 6 if not).

The dashboard has four tabs:

- **Monitor**: a strip with the counts by severity, the findings new and resolved in the last change
  and a small trend line; below it, the findings (one row per kind, with each target as a chip; click a
  chip for the message, the hint and the buttons) above the change history (one line per change).
- **Lineage**: pick a calculated field or parameter to see the fields and parameters it uses, the
  calculated fields that use it and the worksheets it is on, with its formula. Clicking a node in the
  diagram shows its details without redrawing; double-click it (or press "Center on this") to center
  the diagram on it. "Whole workbook" draws everything. A finding's "Show lineage" button opens it here.
- **Documentation**: the latest documentation.
- **Edit**: fix calculated fields in place (below).

Files are written to `<name>.twbdoc/`
next to the workbook (`spec.md`, `spec.html`, `findings.json`, `history.jsonl`), so the
spec can be versioned in Git alongside the workbook (for a `.twbx` open in Tableau Studio,
see `--location` below). Access is local only, and the workbook
changes only when you press Apply in the **Edit** tab (below).
Each finding has a "Copy request" button that copies a request to paste into the Tableau
Agent chat. Below 600px wide (the side pane, or a narrow browser window) the findings and the
history are stacked, the lineage field list becomes a drop-down and the documentation opens in
the browser. The lineage diagram runs top to bottom when it does not fit across, and its details
stay pinned to the bottom of the screen.

**A .twbx open in Tableau Studio (`--location`).** When you open a **.twbx** in Tableau
Studio, Studio (the External Client API) reports only its temporary unpacked copy
(`...\AppData\Local\Temp\TableauTemp\<number>\<name>.twb`) as the workbook's location,
not the .twbx you opened. That folder is deleted when Tableau closes, so twbdoc never writes
there. To use the files next to the workbook (`notes.json`, `history.jsonl`, the Live CI
outputs) and the settings (`.twbdoc.json`) and catalog (`twbdoc-catalog.json`) found from its
folder, give the path of the .twbx you opened with `--location`:

```bash
live_ci.bat --location "C:\work\Superstore.twbx"                      # Live CI
python -m twbdoc notes status --studio --location "C:\work\Superstore.twbx"
python -m twbdoc review --studio --location "C:\work\Superstore.twbx"   # compare with the saved .twbx
```

- Without it, `notes status` / `notes apply` stop with an error (or give notes.json itself
  with `--notes`), and `catalog apply` does not create a catalog.
- `review`, `fix-plan`, `catalog find` and the like carry on without the saved version and
  history, and look for the settings and the catalog from the current folder.
- Live CI does not read the descriptions (notes.json), writes its outputs to `twbdoc_live/` in
  the current folder, and shows a note on the dashboard and the console.
- A .twbx with the same name in the current folder or in `My Tableau Repository\Workbooks` is
  listed as a candidate in the message (never used on its own). Nothing is needed for a
  `.twb`, or when you give the file itself (`watch book.twbx` and so on).
- `temporary_copy` in the JSON of `export --studio` and `studio-status` tells whether the
  location is a temporary copy.

Agent edition: `install_skill.bat` also registers a workspace extension in
`Documents\My Tableau Repository\Packages`. Open **twbdoc Live CI** from the **Extensions**
menu in Tableau Studio to see the dashboard in a side pane while `live_ci.bat` runs (port
8765; while it is stopped the pane explains how to start it). The pane only displays the
dashboard (including the **Edit** tab).

**Edit: fix calculated fields and descriptions in place.** While connected to Tableau Studio, the
**Edit** tab (or "Fix in Edit" on duplicate-formula, uncommented-formula, missing dashboard description
and missing caption findings) changes the open workbook:

- **Merge duplicate calculated fields**: fields with the same formula in the same data source become
  one. Choose the one to keep (the catalog's certified name is suggested, otherwise the most used one);
  worksheets and formulas that use the other move to it, and the other is deleted. Fields whose data
  type, role or table calculation settings differ, or that are both used on one worksheet, are not merged.
- **Formula comments**: write an explanation as `//` comments at the top of the formula (replacing the
  current top comment). You type the text; a description in `notes.json` (written by a person, or a
  twbdoc-explain draft you approved) is offered as the starting text. twbdoc never writes the text itself.
- **Descriptions and captions (accessibility)**: write dashboard descriptions and worksheet captions,
  which screen reader users rely on. Text in `notes.json` (such as approved twbdoc-a11y drafts) is the
  starting text. A dashboard description replaces the first text object (after the title); if there is
  none, a fixed-height text object is added at the top and the other objects move down slightly. Device
  layouts (such as phone) are not changed. A caption also turns on Worksheet > Show Caption.

Every edit is **previewed** first (formulas before and after, worksheets and fields that move) and is
written only when you press **Apply**. The workbook is fetched again just before writing and the edit
stops if it changed after the preview; Tableau's validation (`document:validate`) must pass; the workbook
is not saved. Right afterwards **Undo** (the same as Edit > Undo in Tableau) reverts it. Editing is off
while watching a saved file. Write requests must carry the token embedded in the page and come from
the same origin, so other sites cannot send them.

`python -m twbdoc check` runs the same rules for CI pipelines:

```bash
python -m twbdoc check book.twbx --format json --fail-on warning
python -m twbdoc check --studio --format md      # the workbook open in Tableau Studio
```

Exit codes: 0 pass, 1 parse error, 2 input error, 5 findings at or above `--fail-on`,
6 Tableau Studio not reachable. Rules: `invalid-field`, `broken-reference`, `unused-calc`,
`unused-parameter`, `duplicate-formula`, `extract-row-limit`, `orphan-worksheet`,
`unused-datasource`, `deep-dependency`, `comment-coverage`, `default-sheet-name`,
`placeholder-calc-name`, `uncommented-complex-calc`, `inconsistent-font-size`,
`inconsistent-font-family`, `naming-convention`, `naming-kind-mismatch`, `naming-whitespace`,
`magic-number`, and the accessibility rules `a11y-text-contrast`, `a11y-color-vision`,
`a11y-color-only`, `a11y-too-many-colors`, `a11y-small-font`, `a11y-filter-control`,
`a11y-hover-action`, `a11y-reading-order`, `a11y-dashboard-description`, `a11y-all-caps-title`,
`a11y-sheet-caption`.
Tune them with a `.twbdoc.json` (`rules`, `ignore`, `fail_on`)
next to the workbook.

The font rules compare sheet titles, tooltips, axis titles and similar text against the
workbook's most common size, and flag font names that differ only in case or too many font
families. Set team standards in the `style` section of `.twbdoc.json`:
`font_families` (allowed fonts), `font_sizes` (pt per role: `worksheet-title`,
`dashboard-title`, `tooltip`, `caption`, or `format:<element>` such as `format:axis-title`)
and `max_font_families` (default 3; weights such as Tableau Book / Medium count as one).
With a standard set, differences become warnings instead of info.

Naming rules go in the `naming` section: a regular expression and a description per kind
(`calc`, `lod-calc`, `table-calc`, `boolean-calc`, `parameter`, `worksheet`, `dashboard`).
LOD, table and boolean calculations fall back to the `calc` rule. `"preset": "prefix"`
turns on the common `c_` / `lod_` / `tc_` / `p_` prefixes, and rules you write override it.
`naming-convention` flags names that break the rule; `naming-kind-mismatch` flags names
that follow another kind's rule (for example `lod_` on a formula that is no longer an LOD
expression); `naming-whitespace` flags leading, trailing, repeated or full-width spaces
without any configuration. Renaming a calculated field does not break formulas, because
they refer to fields by internal name.

`magic-number` flags numbers hard-coded in comparisons (`IF [Margin] > 0.1 THEN ...`), one
finding per calculated field, and becomes a warning when the same number appears in two or
more formulas. Hard-coded years also get a relative-date suggestion. Numbers that are not
thresholds are skipped: `0`, `1`, `-1`, `100`, function arguments (the `SPLIT` token, `LEFT`
length, `ROUND` digits, `DATEADD` amount…), multiplication and division (rounding and unit
conversion), comparisons with `INDEX()` / `SIZE()` / `FIRST()` / `LAST()` or with a parameter (list
choice codes such as `[Parameters].[Select] = 2`), and digits inside
strings or comments. List other numbers to skip in `"magic_numbers": {"allow": [0.5, 12]}`.

The `a11y-*` rules check colours, text and dashboard structure against WCAG 2.2 AA and
Tableau's accessibility recommendations: text contrast (4.5:1, or 3:1 for text of 18pt, or
bold 14pt, and larger), colour pairs that protan / deutan / tritan viewers cannot tell apart
(simulated with Machado et al. 2009), colour as the only cue, too many colours, small text,
slider and type-in filter controls, hover-only actions, the first object a screen reader
reads, dashboards without a description, and all-caps titles. They do not judge the content
of descriptions or alt text. Change the thresholds in the `accessibility` section:
`{"min_font_size": 9, "max_colors": 10, "text_contrast": 4.5, "large_text_contrast": 3,
"min_color_difference": 10}` (the defaults; the colour difference is ΔE00). Colours are only
saved in the workbook once you assign them or pick another palette, so default palettes are
not checked.

`python -m twbdoc export` writes the structure of a workbook as JSON for other tools and
the Tableau Agent: data sources and fields, calculated fields (formulas with display names
and with internal names), lineage (direct and all upstream dependencies), what references
each field, where each is used on sheets, parameters, filters, dashboards and actions. The
shape is versioned with `schema_version` (currently 1). It uses no generative AI and is in
both editions.

```bash
python -m twbdoc export book.twbx -o book.json   # a saved workbook
python -m twbdoc export --studio                 # the workbook open in Tableau Studio
```

Agent edition: double-click `install_skill.bat` to install the Tableau Agent skills
**twbdoc-ci** (CI checks), **twbdoc-explain** (descriptions), **twbdoc-review**
(pre-publish review) and **twbdoc-a11y** (accessibility).
The skill runs with the Python found at install time (the bundled Python first), so it
works from the distributed zip on PCs without Python. After
`/reload-skills`, ask the agent to "run the CI check": it explains each finding, proposes
a fix, and applies only the fixes you approve, using Tableau MCP tools, then checks again.
Uncommented formulas, names that break the rule and repeated hard-coded numbers are
proposed together and fixed in **one approval** (one write-back per data source), and
the check is run again to confirm they are gone.
Questions such as "where is this field used?" are answered from the `export` JSON.
Ask the agent to "describe the dashboards and calculated fields" and **twbdoc-explain**
drafts the purpose of the workbook and each dashboard, how to read them, what each
calculated field means and a glossary, shows the drafts, and saves only what you approve
to `notes.json`.
Ask the agent to "make this accessible" or "write captions" and **twbdoc-a11y** explains
the `a11y-*` findings, drafts dashboard descriptions (purpose, how to read, how to use
the filters and legends, keyboard use) and worksheet captions, and saves only what you
approve to `notes.json`; you then write them into the workbook from the Live CI **Edit**
tab after a preview. Alt text for images is not handled, because where Tableau stores it
in the workbook is not known.

When generating documentation, twbdoc includes the descriptions in
`<name>.twbdoc\notes.json` next to the workbook, if the file exists (workbook purpose and
glossary in chapter 1, dashboard purpose and how to read it in chapter 3, calculated
field descriptions in chapter 8). Without the file the documentation is unchanged.
AI-written descriptions are labelled "AI-written description" with a request to review
them. Each item has `"source": "ai"` or `"human"`; change it to `"human"` when you edit
`notes.json` by hand, and the skill never overwrites it. Calculated field descriptions
keep a hash of the formula they describe, and are flagged as possibly out of date when
the formula changes (comments and spacing are ignored). A dashboard's `description` and a
worksheet's `caption` (in `worksheets`) are the texts the Live CI Edit tab writes into
the workbook for accessibility.

```bash
python -m twbdoc notes status book.twbx                     # what has a description (JSON)
python -m twbdoc notes apply book.twbx --draft draft.json   # merge a draft and save
```

`notes apply` adds the formula hashes and keeps `"human"` items (`--dry-run` to preview,
`--source human` for descriptions you wrote yourself). twbdoc itself uses no generative AI.
With `--studio` and a `.twbx`, give the path of the .twbx you opened with `--location`
(see Live CI above).

Ask the agent to "review before publishing" and **twbdoc-review** summarises what changed
since the saved file (or a version you give), what was fixed and what remains, using the
Live CI history too, and writes publish notes and a Git commit message. It does not change
the workbook. The facts come from two commands that also work on their own:

```bash
python -m twbdoc review --studio                   # changes since the saved file (JSON)
python -m twbdoc review new.twbx --base old.twbx   # compare two versions
python -m twbdoc fix-plan --studio                 # findings grouped for bulk fixes (JSON)
```

`review` returns the structural changes, new / resolved / remaining findings and the Live
CI history (`<name>.twbdoc\history.jsonl`). `fix-plan` groups uncommented formulas, names
and hard-coded numbers (per value) with the internal names, data sources and formulas
needed to fix them. Both report facts only; the wording and fixes come from the skills.

### Catalog of shared definitions (twbdoc-catalog.json)

When several workbooks build the same metric, they drift apart: the same formula gets
different names, or the same name gets different formulas. Put a **catalog**,
`twbdoc-catalog.json`, in the project folder to keep the agreed metrics, dimensions and
terms in one place and compare the workbooks with it.

```json
{
  "schema_version": 1,
  "entries": [
    {
      "id": "profit_ratio",
      "name": "Profit Ratio",
      "kind": "metric",
      "definition": "Profit as a share of sales",
      "formula": "SUM([Profit]) / SUM([Sales])",
      "synonyms": ["Margin"],
      "owner": "Sales planning",
      "status": "certified",
      "source": "human"
    }
  ]
}
```

`kind` is `metric`, `dimension` or `term`. `status` is `draft`, `candidate`, `certified`
or `deprecated` (with `replaced_by` naming the successor's id). `source` is `"ai"` or
`"human"`, and **only people can certify or deprecate** (an entry with `source: "ai"` and
`certified` is an error). `formula` uses display names; spacing, case, comments and data
source names are ignored, and references to other calculations are expanded, so renaming
a referenced field does not break the match.

`check`, `review`, `fix-plan` and Live CI look for the catalog from the workbook's folder
(the current folder for an unsaved Studio workbook, or a .twbx open in Studio without
`--location`) up to the root, or use `--catalog`,
and then add these rules. Live CI checks again when the catalog changes.

| Rule | Finds |
|---|---|
| `catalog-not-using-certified` | The same formula as a certified metric under another name |
| `catalog-definition-conflict` | The name of a catalog entry with a different formula (warning when certified, info otherwise) |
| `catalog-deprecated` | A metric the catalog marks as deprecated |
| `catalog-matches-candidate` | The same formula as a draft or candidate entry under another name (info: align the names and ask for certification) |

The Live CI header shows the number of entries (and certified entries) in the catalog in
use, and "Copy request" on a catalog finding asks the agent to follow the catalog without
changing it.

```bash
python -m twbdoc catalog find "Profit Ratio"            # look up by name, synonym or definition (JSON)
python -m twbdoc catalog find --formula "SUM([Profit]) / SUM([Sales])"   # look up by formula
python -m twbdoc catalog scan <folder>                  # compare the workbooks under a folder
python -m twbdoc catalog scan <folder> --format json --fail-on warning
python -m twbdoc catalog apply --draft draft.json       # merge an AI draft into the catalog
python -m twbdoc catalog apply --draft draft.json --source human   # written / certified by people
python -m twbdoc catalog apply --from-notes book.twbdoc\notes.json # import a notes.json glossary
python -m twbdoc catalog status                         # entries by status (JSON)
python -m twbdoc catalog verify gross_margin --tableau-value 0.231 --target-value 0.231 \
    --condition "Nov 2026, all regions" --target "dbt: gross_margin"   # record a value comparison
python -m twbdoc catalog export --model orders --time-dimension order_date -o metrics.yml  # to dbt
```

**Agent edition**: before writing a new calculated field, the twbdoc-ci skill looks it up
with `catalog find` and uses a certified definition when there is one. Otherwise it writes
the calculation as usual and, after approval, adds it to the catalog as a candidate (the
skill cannot certify or deprecate). With `--studio`, `catalog find` / `apply` / `status`
look for the catalog from the folder of the workbook open in Tableau Studio (for a .twbx,
give its path with `--location`).

Besides the catalog rules, `catalog scan` finds the same formula under different names
(`catalog-same-formula`) and the same name with different formulas (`catalog-same-name`)
across workbooks, and lists formulas used in two or more workbooks that are not in the
catalog yet as **catalog candidates**. Each candidate has a `level` (`row`, `aggregate`,
`lod` or `table_calc`). Formulas whose value depends on the view (table calculations,
INCLUDE / EXCLUDE LOD expressions, and formulas that use parameters, user functions,
analytics extensions or RAWSQL, or that reference such formulas) would not give the same
value in a semantic layer such as a data warehouse, so they are listed separately as
**not promotable** (`not_promotable`) with the reasons. The same result is in each
calculated field's `promotion` in the `export` JSON.

**Promoting to a semantic layer**: before certifying, compare the catalog metric with its
replacement (for example a warehouse metric) under the same condition and record it with
`catalog verify` (exit code 5 when the values differ; the record is kept either way).
`catalog export` writes the certified metrics as dbt Semantic Layer (MetricFlow) YAML
(`semantic_models` and `metrics`). Only simple aggregations such as `SUM([Sales])` and
ratios of aggregations such as `SUM([Profit]) / SUM([Sales])` are translated; other formulas
are skipped with the reason. Pass a mapping from Tableau field names to columns with
`--columns`, as a JSON file or as the JSON itself (for example `{"Sales": "sales_amount"}`), and `--require-verified` to export only metrics whose values matched. The YAML
is a starting point to review in a pull request; twbdoc never writes to the warehouse.

`catalog apply` never lets an AI draft overwrite a
`"human"` entry, set `certified` / `deprecated`, or add an entry whose name (or synonym)
another entry already has (`--dry-run` to preview).

## What the documentation contains

| Chapter | Contents |
| --- | --- |
| Contents | Table of contents linking to every chapter and section |
| Summary for Handover and Support Requests | A short, unnumbered summary at the top (see below) |
| 1. Workbook Overview | Version, build, and counts of each element |
| 2. Data Sources and Preparation | Connections, data model diagram (one Mermaid diagram: box = logical table, dotted line = relationship, solid line = join, inner box = union, keys shown with data types), relationship/join/union tables, field changes (rename, data type, hidden, geographic role), data source and extract filters, live or extract. Workbooks with no relationship/join definitions (extract-only, etc.) show the tables and their fields instead |
| 3. Dashboards | Preview image (workbook thumbnail), size, layout (indented list + layout diagram SVG). Fixed-size dashboards use the same pixel notation as Tableau's Position/Size pane |
| 4. Dashboard Actions | Filter / Highlight / Go to URL / Go to Sheet / Change Set Values / Change Parameter, with how the action is run, source (including excluded sheets), target and fields |
| 5. Worksheets | Title, data sources, calculated fields and parameters used, dashboards the sheet appears on |
| 6. Filters | Shared (context) filters and per-worksheet filters, with the field and the setting ("Keep only A, B", "Exclude C", ranges, etc.) |
| 7. Parameters | Data type, current value and allowable values (Range / List / All) |
| 8. Calculated Fields | Lineage (dependency diagram with links to each field), data type, role, comments (in Tableau and in the formula), referenced fields, worksheets using it, and the formula (internal IDs resolved to display names). Unused fields are flagged with ⚠ |
| 9. Table Calculations | Per-field settings by worksheet (field, aggregation, calculation type, Compute Using) and the default settings stored on the calculated field. "Specific Dimensions" is shown with the ordering fields |
| 10. Aliases | "Member → Alias" table for each field |
| 11. Formatting | Fonts, sizes, colours and other settings (workbook / worksheet / dashboard) |
| 12. Health Check | Automated maintenance checks: unused calculated fields and parameters, duplicate formulas, extract row limits (⚠ Warning); worksheets not on a dashboard, unused data sources, deep dependency chains, comment coverage (ℹ Info). The warning count also appears in chapter 1 |
| 13. Accessibility | The colours of each field on Color, with swatches and how protan / deutan / tritan viewers see them, and the `a11y-*` findings (default thresholds) |
| 14. Field List by Table (Reference) | Every field with its data type and sample values read from the bundled data |

### Summary for handover and support requests

The top of the documentation has a short summary to hand over first, for a handover or when asking the
analytics team for help. It is plain text you can paste as is into Teams, email or a support request, in two templates.

- **For a handover**: purpose, dashboards, data (connection type, live or extract, connection), filters and
  parameters on dashboards, main calculated fields (those used on dashboards) and things to watch (health check
  warnings). Long lists end with "and n more (chapter n)".
- **For a support request**: places to write what you need help with, what you expect, what you have tried and
  which dashboard or sheet, followed by facts about the workbook.

In the HTML version, Copy puts the summary on the clipboard. To keep server names and file locations out of it,
clear "Include connections" before copying (the Markdown version always includes them).
The purpose and the dashboard and calculated field descriptions come from notes.json. Without them, the purpose
reads "(not written)", dashboards list their sheets, and calculated fields show the formula on one line without comments.
In the Agent edition, the twbdoc-explain skill can draft the purpose and descriptions.

## Sample values (chapter 14)

Up to five distinct values per field are read from the data bundled in the twbx,
so the documentation can answer "what is actually in this field?".

| Data format inside the twbx | Supported |
| --- | --- |
| .csv / .txt | Yes (standard library only) |
| .xlsx | Yes (standard library only) |
| .hyper (Tableau extract) | Yes, but requires `pip install tableauhyperapi` (a note is shown if it is missing) |
| .xls (legacy Excel) | No |

- Fields that cannot be read are shown as "(not available)" (hidden fields are
  not included in extracts, so they cannot be read)
- Use `--no-sample` to skip sampling entirely (for confidential data)

## Architecture

The overall structure, data flows, the split of roles between people and AI, and how to
extend twbdoc are described in [docs/architecture.en.md](docs/architecture.en.md).

## Terminology

Terms follow the official Tableau Help in both languages, for example
"Compute Using" / 「次を使用して計算」, "Percent of Total" / 「合計に対する割合」,
"Go to URL" / 「URL に移動」, "Number (whole)" / 「数値 (整数)」, so that the
documentation matches what users see in Tableau Desktop.

- English: <https://help.tableau.com/current/pro/desktop/en-us/default.htm>
- Japanese: <https://help.tableau.com/current/pro/desktop/ja-jp/default.htm>

## Licence

MIT License. See [LICENSE](LICENSE).

The component CSS bundles modest-ui v2.1.1 (MIT License, Copyright (c) 2026 Marcus Michaels;
`app/twbdoc/assets/modest-ui.css`, with the full licence at the top of the file).
The colour and typeface values of the "Digital Agency" theme come from the design tokens of the
Digital Agency Design System code snippets ([design-system-example-components-html](https://github.com/digital-go-jp/design-system-example-components-html), MIT License,
Copyright (c) 2025 Digital Agency of Japan), kept in `app/twbdoc/theme.py`.
