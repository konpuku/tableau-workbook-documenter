# twbdoc architecture

twbdoc (tableau-workbook-documenter) parses Tableau workbooks (`.twbx` / `.twb`), writes
documentation, checks maintenance risks as CI, and gives people and AI agents (Tableau Agent)
the facts they need when they build dashboards together. This document describes the overall
structure, the data flows and the design rules. For usage, see the [README](../README.en.md).
(Japanese: [architecture.md](architecture.md))

## 1. Design principles

| Principle | What it means | Why |
|---|---|---|
| Standard library only | `app/twbdoc/` runs on the Python standard library alone | It can be distributed to locked-down Windows PCs with a bundled Python and no installation |
| No generative AI | twbdoc itself is deterministic and never writes prose or fixes | Results are reproducible, work offline and can gate CI |
| Facts and judgement are separate | twbdoc outputs facts (JSON); Tableau Agent explains and proposes; people decide | Each role has a clear responsibility |
| AI writes proposals | Anything AI writes carries `source: "ai"` and never overwrites what people wrote | Human judgement is protected and AI output stays identifiable |
| Files are the source of truth | Settings, descriptions and the catalog are JSON files you can keep in Git | Diffs, reviews and history come for free |
| Official Tableau terms | Japanese and English wording follows the Tableau help | Users read the same words as on screen |
| modest-ui and themes | Components come from the bundled modest-ui CSS; colours and typefaces only from the tokens in `theme.py`. Themes (light, dark, Digital Agency; default follows the OS) switch with `<html data-theme>` and can be overridden in the `theme` section of `.twbdoc.json`. No web fonts | Fits the reader's preference and environment while keeping readability (contrast of 4.5:1 or more) in every theme, and the same look offline |

## 2. Overview

```mermaid
flowchart LR
    subgraph inputs[Inputs]
        file[Saved<br>.twbx / .twb]
        studio[Tableau Studio<br>External Client API<br>unsaved edits included]
    end

    subgraph core[twbdoc app/twbdoc standard library only]
        loader[loader<br>read XML]
        parsers[parsers<br>XML to model]
        model[(model<br>immutable dataclasses)]
        renderers[renderers<br>Markdown / HTML / export JSON]
        ci[ci<br>rules, diff, review, fix plan]
        catalog[catalog<br>shared definitions]
        notes[notes<br>descriptions]
        live[live<br>watching, local web server]
    end

    subgraph files[Files kept in Git]
        cfg[.twbdoc.json<br>CI settings]
        notesf[name.twbdoc/notes.json<br>descriptions]
        cat[twbdoc-catalog.json<br>catalog]
        out[name.twbdoc/<br>spec, findings, history]
    end

    subgraph users[People and tools]
        cli[CLI / bat]
        browser[Browser<br>live dashboard]
        panel[Studio side pane<br>workspace extension]
        agent[Tableau Agent<br>skills]
        human[People<br>review, certify]
    end

    file --> loader
    studio --> live --> loader
    loader --> parsers --> model
    model --> renderers
    model --> ci
    catalog --> ci
    notes --> renderers
    cfg --> ci
    notesf --> notes
    cat --> catalog
    ci --> out
    renderers --> out
    live --> browser
    live --> panel
    cli --> core
    agent -- run_ci.cmd --> cli
    agent -- draft apply --> notesf
    agent -- candidate draft apply --> cat
    human -- certify, edit --> cat
    human -- edit --> notesf
```

## 3. Modules

```text
app/
├── twbdoc/                 # the tool (shared by both editions; never branched per edition)
│   ├── cli.py              # documentation CLI and subcommand dispatch
│   ├── commands.py         # check / export / notes / review / fix-plan / catalog / watch / studio-status
│   ├── loader.py           # twbx (zip) / twb to XML; rejects DOCTYPE and ENTITY
│   ├── model.py            # intermediate model (frozen dataclasses)
│   ├── parsers/            # XML to model (data sources, calculated fields, sheets, dashboards…)
│   ├── renderers/          # model to Markdown / HTML / export JSON (per chapter)
│   ├── health.py           # health check (a documentation chapter; base of the CI rules)
│   ├── ci/                 # CI: rules, config, diff, review, fix plan, catalog rules, accessibility (a11y_rules.py)
│   ├── notes.py            # descriptions (notes.json): read, write, merge; also dashboard descriptions and captions
│   ├── catalog.py          # catalog (twbdoc-catalog.json): read, validate, merge, normalise formulas
│   ├── promotion.py        # classify calculations (row, aggregate, LOD, table calc) and whether they can be promoted
│   ├── semantic.py         # export certified metrics to a semantic layer definition (dbt)
│   ├── edits.py            # XML rewrites for editing calculated fields (merge duplicates, formula comments)
│   ├── text_edits.py       # XML rewrites for captions and dashboard descriptions (accessibility)
│   ├── live/               # Studio discovery and fetching, file watching, watch loop, HTTP + SSE server, editing (editor.py),
│   │                       #   the saved location of the Studio workbook (location.py: .twbx temporary copies, --location)
│   ├── sampler.py          # sample values (hyper / csv / xlsx)
│   ├── theme.py            # look and feel (themes and tokens; components in assets/modest-ui.css)
│   ├── colors.py           # colour maths (contrast ratio, colour vision simulation, ΔE00)
│   └── i18n.py             # Japanese and English wording
├── skills/                 # Tableau Agent skills (Agent edition only)
│   ├── twbdoc-ci/          # checks, fixes, questions, catalog lookups (entry point: scripts/run_ci.cmd)
│   ├── twbdoc-explain/     # description drafts (notes.json)
│   ├── twbdoc-review/      # pre-publish review
│   └── twbdoc-a11y/        # accessibility: dashboard description and caption drafts (notes.json)
├── studio_extension/       # side pane in Studio (workspace extension, Agent edition only)
└── *.ps1                   # launch, distribution, installation (UTF-8 with BOM)
```

`dev/macos/` at the repository root holds scripts for developing and testing on macOS (the skills' launcher
there is `run_ci.sh`). They are not in the distribution zips.

Parsers and renderers meet only at the **intermediate model**. To add something, add parsing to
`parsers/`, the type to `model.py` and the output to `renderers/`. CI rules take only the model.

## 4. Main flows

### 4.1 Documentation (generate_doc.bat / `python -m twbdoc book.twbx`)

1. `loader` unpacks the twbx and reads the XML safely.
2. `parsers` build a `Workbook` model. Formulas are kept both as written (internal names such
   as `[Calculation_123]`) and with display names.
3. `renderers` write Markdown per chapter and convert it to HTML. If `notes.json` exists, its
   descriptions are added, and AI-written ones are labelled.
   The unnumbered "Summary for Handover and Support Requests" at the top (`renderers/brief.py`) builds plain text
   from the same model, notes and health check results, inside a code block with the language `brief`. In HTML it
   gets a Copy button and an "Include connections" checkbox.

### 4.2 CI checks (`check`)

- A rule is a pure function from `Workbook` to `Finding`s (id, rule, severity, target, message,
  fix_hint, fix_tools).
- The `id` is a **stable ID** built from the rule and the target, so the same problem keeps the
  same ID across edits. It drives new / resolved detection and exclusions in `.twbdoc.json`.
- `.twbdoc.json` is searched for from the workbook's folder upwards: severity overrides,
  exclusions, naming conventions and allowed numbers.
- When a catalog (`twbdoc-catalog.json`) is found, the catalog rules are added (section 6).
- The accessibility rules (`a11y-*`, `ci/a11y_rules.py`) check colours, text and dashboard
  structure against WCAG 2.2 AA and Tableau's recommendations. `parsers/colors.py` reads colour
  assignments into `ColorEncoding`, `parsers/text_styles.py` reads text colour, bold and background
  into `TextStyle`, and `colors.py` (standard library only) does the maths. Thresholds live in the
  `accessibility` section of `.twbdoc.json`. Chapter 13 of the documentation
  (`renderers/accessibility.py`) runs the same checks with the default thresholds.
- Exit code 5 when a finding at `--fail-on` or above exists, so it works in GitHub Actions too.

### 4.3 Live CI (`watch` / live_ci.bat)

```mermaid
sequenceDiagram
    participant S as Tableau Studio
    participant R as LiveRunner
    participant W as Browser / Studio side pane
    loop every 2 seconds
        R->>S: GET /v0/workbook (light: unsaved flag, sheets)
        alt sheets changed / 5 seconds passed
            R->>S: GET /v0/workbook/document (XML)
            R->>R: parse, CI, diff with previous, documentation
            R-->>W: notify over SSE (/events)
        end
    end
    W->>R: GET /api/state, /api/lineage, /spec.html
```

- Discovery: `%LOCALAPPDATA%\Tableau\Tableau\ExternalApi\<pid>.json` (non-localhost URLs are
  ignored). The token is never printed.
- Two-step fetching: the light `/v0/workbook` every time, the heavy XML when the structure
  changes and at a fixed interval (formula edits do not show in the sheet list).
- If the workbook cannot be parsed mid-edit, the previous results stay.
- `notes.json` and the catalog are watched by modification time; a change re-renders even when
  the workbook is the same.
- The server listens on `127.0.0.1` only. It writes to the workbook only when a person presses Apply in **Edit** (4.3.1). For a saved workbook it writes
  `spec.md`, `spec.html`, `findings.json` and `history.jsonl` to `<name>.twbdoc/`.
- Without Studio it falls back to watching the saved file's modification time.
- The page (`assets/live.html`) has four tabs: **Monitor**, **Lineage**, **Documentation** and **Edit**.
  - Monitor: a strip of counts (severity, new/resolved in the last change, trend), then findings (one row per
    kind, `Finding.category`, with targets as chips) above the change history.
  - Lineage: nodes (calculated fields, parameters, fields, worksheets) and edges from `GET /api/lineage`
    (`lineage_graph` in `renderers/lineage.py`), drawn as SVG in the page, either around the selected field or for
    the whole workbook.
  - History entries for new and resolved findings carry `category`; removed items keep their previous display name.

#### 4.3.1 Editing (merging duplicates, formula comments)

- The External Client API has no calculated-field editing, so `live/editor.py` rewrites the workbook XML
  with the deterministic functions in `edits.py` and `text_edits.py` and applies it. No text is
  generated: comments, descriptions and captions come from the user's input or `notes.json`.
- A dashboard description replaces the first text object (after the title); if there is none, a
  fixed-height text zone is added after the title in the top vertical container (a horizontal top
  container is wrapped in a new vertical one). A caption is written and shown by adding
  `<card type='caption'>` to the sheet's window.
- Flow: preview (`GET /v0/workbook/document`, rewrite, show before/after, nothing written) → apply when the
  person presses Apply (fetch again and stop if it changed, `POST /v0/workbook/document:validate`, then
  `POST /v0/workbook/document`) → optional undo (`POST /v0/workbook:undo`, only if nothing changed since).
- A merge removes the dropped field from the data source and the worksheet copies, then renames its
  internal name in every remaining reference (formulas, column instances, shelves, filters and so on).
  Fields with different data types, roles or table calculation settings, fields used together on one
  worksheet, and internal names shared with another data source are not merged.
- Write requests are checked for the Host, a JSON Content-Type, the Origin and the token embedded in the page.

### 4.4 Tableau Agent skills (Agent edition)

```mermaid
flowchart LR
    user[User] -- request --> agent[Tableau Agent]
    agent -- run_ci.cmd check / export / fix-plan / catalog find --> twbdoc[twbdoc CLI]
    twbdoc -- facts JSON --> agent
    agent -- explanation, proposed fix --> user
    user -- approval --> agent
    agent -- Tableau MCP tools<br>apply-datasource etc. --> studio[Tableau Studio]
    studio -- change --> live[Live CI] -- finding resolved --> user
```

- Skills call twbdoc through `scripts/run_ci.cmd`, written at install time, so they work with
  the Python found then (often the bundled one) even when `python` is not on PATH.
- twbdoc only returns facts as JSON; the skill (the Tableau Agent's AI) writes the wording and
  the fixes.
- The workbook is changed only after the user approves, with Tableau MCP tools. An existing
  calculated field is changed with `get-datasource-xml` → edit → `validate-calculated-field` →
  `apply-datasource` (`author-calc` only creates new fields).

## 5. Files and who writes them

| File | Where | Written by | How twbdoc treats it |
|---|---|---|---|
| `.twbdoc.json` | the workbook's folder or above | people | read as CI settings |
| `<name>.twbdoc/notes.json` | next to the workbook | AI (drafts) / people | merged by `notes apply`; AI never overwrites people's items; formula hashes flag stale descriptions |
| `twbdoc-catalog.json` | the project folder | AI (drafts, candidates) / people (certify, deprecate) | merged by `catalog apply`; only people certify or deprecate |
| `<name>.twbdoc/spec.*`, `findings.json`, `history.jsonl` | next to the workbook | twbdoc | Live CI output; `review` reads the history |

`source` is `"ai"` or `"human"`. Set it to `"human"` when you edit a file by hand.

In Studio, "next to the workbook" and "the workbook's folder" are based on `location` from
`GET /v0/workbook`. When a .twbx is open, though, `location` is its temporary unpacked copy
(`TableauTemp\<number>\<name>.twb`) and the API does not give the .twbx path. `live/location.py`
detects the temporary copy; twbdoc then never uses that folder and instead uses the .twbx the
user gives with `--location` (without it, the location is unknown and twbdoc says so).

## 6. The catalog and the loop that grows it

When the same metric is built separately in several workbooks, names and formulas drift apart.
The catalog keeps the agreed definitions in one place and compares the workbooks with it.

```mermaid
flowchart LR
    find[Find<br>catalog scan<br>same formula, other names] --> cand[Propose<br>AI drafts<br>catalog apply]
    cand --> agree[Agree<br>people review]
    agree --> cert[Certify<br>source: human<br>status: certified]
    cert --> use[Use when building<br>catalog find<br>Live CI findings]
    use --> find
    cert --> verify[Compare values<br>catalog verify]
    verify --> promote[Promote to a semantic layer<br>catalog export<br>review in a PR]
```

- **Comparing formulas**: formulas with display names are normalised (spacing, case, comments
  and data source names are ignored). Two hashes are compared: one with references to other
  calculations expanded and one without. **Either matching counts as the same**, so renaming a
  referenced field does not create false findings.
- **Rules**: same formula as a certified metric under another name / same name as an entry with a
  different formula / a deprecated metric in use / same formula as a draft or candidate (info).
  Comparisons across workbooks run in `catalog scan`.
- **Status flow**: draft → candidate → certified → deprecated. Only people can certify or
  deprecate; a catalog with an AI-sourced (`source: "ai"`) certified entry is rejected on load.
- **Promotable or not**: calculations are classified as row level, aggregate, LOD expression or
  table calculation (following references and taking the heavier one). Formulas whose value
  depends on the view (table calculations, INCLUDE / EXCLUDE, parameters, user functions…) are
  left out of the candidates with the reasons (`promotion.py`).

## 7. Editions and distribution

| | Standalone | Agent |
|---|---|---|
| Generative AI | none | Tableau Agent's AI (twbdoc itself uses none) |
| Contents | the tool, generate_doc.bat, live_ci.bat | Standalone + skills, install_skill.bat, Studio side pane |
| Build | `build_distribution.ps1` | `build_distribution.ps1 -Edition Agent` |

- The shared part (`app/twbdoc/`) is never branched per edition. Agent-only files are listed in
  `$AgentOnlyPaths` in `build_distribution.ps1` and removed from the Standalone zip (also
  verified in `release.yml`).
- `install_skill.bat` installs the skills into `My Tableau Repository\Tableau Agent\skills` and
  the side pane into `My Tableau Repository\Packages`.

## 8. Extending twbdoc

| To add | Steps |
|---|---|
| A CI rule | Add a function of the model in `ci/` and call it from `run_checks`. Add the ID to `RULE_IDS` and a row to the twbdoc-ci skill's fix table (a test checks this) |
| A documentation chapter | Parsing in `parsers/`, types in `model.py`, output in `renderers/`, wording in `i18n` |
| A command for the skills | Add a subcommand in `commands.py` and route it in `skills/twbdoc-ci/scripts/twbdoc_ci.py` |
| A catalog field | Change `CatalogEntry`, `parse_catalog` and `entry_to_dict` together and consider `SCHEMA_VERSION` |
| Colours or typefaces | Never hard-code colours: use the tokens in `theme.py` (`var(--mdst-…)` / `var(--twb-…)` in HTML, `color()` with the light values in SVG). A new token needs a value in every theme of `TOKENS`, and text colours also go in `TEXT_COLORS` (a test checks contrast). The Studio pane (`ext/index.html`) writes the values directly, so keep them equal to `theme.py` (a test checks this) |

Add tests in `tests/` whenever behaviour changes. CI runs on ubuntu / windows × Python 3.10 / 3.12.

## 9. Constraints and known limits

- Accessibility checks only see what the workbook saves. Default palettes are not saved, so
  they are not checked. Colour vision is simulated (Machado et al. 2009), and the content of
  descriptions and alt text is not judged.
- Alt text for images is not written, because where Tableau stores it in the workbook XML is not
  known. The size and position of an added text object are approximate and Tableau lays it out
  again; device layouts are not changed.
- The External Client API has no events, so Live CI polls.
- Neither the External Client API nor Tableau MCP can delete calculated fields; deleting is
  left to the user.
- Formula comparison is deterministic (normalised text and hashes). Deciding whether two
  differently written formulas mean the same is left to the agent.
- Some Tableau calculations depend on the view (table calculations, LOD expressions, filter
  order), so not all of them can move to a warehouse. `promotion.py` decides from the formula
  text and its references; conditions that do not appear in the formula (such as filter
  order) cannot be detected, so values still need to be compared.
