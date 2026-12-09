"""サブコマンド `check` (CI チェック)・`export` (構造の JSON)・`watch` (ライブ監視)。

    python -m twbdoc check book.twbx [--format text|json|md] [--fail-on warning]
    python -m twbdoc check --studio --format json      # 編集中のワークブックを検査
    python -m twbdoc export book.twbx [--output book.json]
    python -m twbdoc export --studio                    # 編集中のワークブックの構造
    python -m twbdoc notes status book.twbx             # 説明 (notes.json) の有無・古さ
    python -m twbdoc notes apply --draft d.json --studio  # 説明の下書きを結合して保存
    python -m twbdoc review --studio                    # 保存済みとの差分・指摘の新規/解消/残り
    python -m twbdoc fix-plan --studio                  # まとめて直せる指摘を直す単位ごとに
    python -m twbdoc catalog scan <フォルダ>            # ワークブック横断の意味のずれ・台帳の候補
    python -m twbdoc catalog apply --draft d.json       # 台帳 (twbdoc-catalog.json) に下書きを結合
    python -m twbdoc catalog status                     # 台帳の状態ごとの件数
    python -m twbdoc catalog find 利益率 [--formula F]   # 計算を書く前に台帳を探す
    python -m twbdoc watch                              # Tableau Studio を監視
    python -m twbdoc watch book.twbx                    # 保存済みファイルを監視

台帳 (twbdoc-catalog.json) は --catalog で指定するか、ワークブック (Studio で未保存なら
カレントフォルダ) から親フォルダへ遡って探す。見つかれば check などの検査に台帳のルールが加わる。

Studio で .twbx を開いているとき、Studio は展開した一時コピー (TableauTemp) の場所しか返さない。
notes.json・履歴・設定・台帳を一時フォルダで扱わないよう、開いた .twbx を --location で受け取る
(live/location.py)。

既存の `python -m twbdoc <files>` (設計書生成) はそのまま動く。
"""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from . import __version__
from .ci.config import FAIL_ON_CHOICES, find_config, load_config, should_fail
from .ci.report import to_json, to_markdown, to_report_dict, to_text
from .ci.rules import run_checks, studio_invalid_fields
from .errors import InvalidFileError, TwbDocError
from .i18n import LANGUAGE_CHOICES, Translator, get_translator
from .loader import load_workbook_xml, parse_workbook_xml_bytes
from .parsers import parse_workbook

EXIT_OK = 0
EXIT_PARSE_ERROR = 1
EXIT_INPUT_ERROR = 2
EXIT_CHECK_FAILED = 5
EXIT_STUDIO_UNAVAILABLE = 6

SUBCOMMANDS = (
    "check", "export", "notes", "review", "fix-plan", "catalog", "watch", "studio-status",
)


def run_subcommand(argv: list[str]) -> int:
    command, rest = argv[0], argv[1:]
    if command == "check":
        return check_main(rest)
    if command == "export":
        return export_main(rest)
    if command == "notes":
        return notes_main(rest)
    if command == "review":
        return review_main(rest)
    if command == "fix-plan":
        return fix_plan_main(rest)
    if command == "catalog":
        return catalog_main(rest)
    if command == "studio-status":
        return studio_status_main(rest)
    return watch_main(rest)


# --- studio-status -----------------------------------------------------------


def studio_status_main(argv: list[str]) -> int:
    """Tableau Studio に接続できるかを JSON で返す (接続できれば 0、できなければ 6)。

    live_ci.ps1 が Studio 監視とファイル監視のどちらで起動するかの判定に使う。
    """
    from .live.location import is_temporary_location
    from .live.studio import StudioError, connect

    parser = argparse.ArgumentParser(
        prog="twbdoc studio-status",
        description="Report whether Tableau Studio's External Client API is "
        "reachable, as JSON (exit 0 if reachable, 6 if not).",
    )
    parser.add_argument("--workbook", help="pick the Tableau instance by workbook title/path")
    parser.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    args = parser.parse_args(argv)
    t = get_translator(args.lang)
    status: dict = {"available": False, "workbook": None, "location": None, "unsaved": None, "reason": ""}
    try:
        client = connect(workbook=args.workbook)
        info = client.workbook()
    except StudioError as error:
        status["reason"] = t(
            "Tableau Studio に接続できません (起動していないか、"
            "External Client API が無効、または Tableau Plus のライセンスがない可能性があります)",
            "Cannot connect to Tableau Studio (it is not running, the External "
            "Client API is off, or there is no Tableau Plus license)",
        )
        status["detail"] = str(error)
        print(json.dumps(status, ensure_ascii=False))
        return EXIT_STUDIO_UNAVAILABLE
    status.update(
        available=True,
        workbook=info.get("title"),
        location=info.get("location"),
        unsaved=bool(info.get("unsavedChanges")),
        temporary_copy=is_temporary_location(info.get("location")),
    )
    print(json.dumps(status, ensure_ascii=False))
    return EXIT_OK


# --- check -----------------------------------------------------------------


def _check_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twbdoc check",
        description="Run CI checks on Tableau workbooks (or the workbook "
        "open in Tableau Studio).",
    )
    parser.add_argument("files", nargs="*", help="input files (.twbx / .twb)")
    parser.add_argument(
        "--studio",
        action="store_true",
        help="check the workbook open in Tableau Studio (unsaved edits included)",
    )
    parser.add_argument("--workbook", help="with --studio: pick the Tableau instance by workbook title/path")
    parser.add_argument("--format", choices=("text", "json", "md"), default="text")
    parser.add_argument(
        "--fail-on",
        choices=FAIL_ON_CHOICES,
        default=None,
        help="exit with 5 when a finding at this severity or above exists "
        "(default: the config's fail_on, else error)",
    )
    parser.add_argument("--config", type=Path, default=None, help="path to .twbdoc.json")
    parser.add_argument("--catalog", type=Path, default=None, help=_CATALOG_HELP)
    parser.add_argument("--output", "-o", type=Path, default=None, help="also write the report to this file")
    parser.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    return parser


_CATALOG_HELP = (
    "path to twbdoc-catalog.json (default: searched from the workbook's folder, "
    "or the current folder, up to the root)"
)


def _attach_catalog(config, explicit: Path | None, start: Path | None, t: Translator):
    """台帳を読み、検査の設定に付ける。見つからなければ設定はそのまま。

    台帳の形が不正なら InvalidFileError。
    """
    from dataclasses import replace

    from .catalog import find_catalog, load_catalog

    path = explicit or find_catalog(start or Path.cwd())
    if path is None:
        return config
    return replace(config, catalog=load_catalog(path, t))


def check_main(argv: list[str]) -> int:
    args = _check_parser().parse_args(argv)
    t = get_translator(args.lang)
    if not args.files and not args.studio:
        print(t("[エラー] ファイルか --studio を指定してください。",
                "[Error] Give input files or --studio."), file=sys.stderr)
        return EXIT_INPUT_ERROR
    reports: list[dict] = []
    all_findings: list = []
    exit_code = EXIT_OK
    try:
        start = Path(args.files[0]) if args.files else Path.cwd()
        config = load_config(args.config or find_config(start), t)
        config = _attach_catalog(config, args.catalog, start, t)
    except InvalidFileError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    fail_on = args.fail_on or config.fail_on

    for name in args.files:
        path = Path(name)
        try:
            root = load_workbook_xml(path, t)
            workbook = parse_workbook(root, source_file=path.name)
        except InvalidFileError as error:
            print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
            exit_code = max(exit_code, EXIT_INPUT_ERROR)
            continue
        except (TwbDocError, Exception) as error:  # noqa: BLE001
            print(f"{t('[エラー]', '[Error]')} {path.name}: {error}", file=sys.stderr)
            exit_code = max(exit_code, EXIT_PARSE_ERROR)
            continue
        findings = run_checks(workbook, t, config=config)
        all_findings.extend(findings)
        reports.append(to_report_dict(path.name, findings))

    if args.studio:
        code, report, findings = _check_studio(args.workbook, config, t)
        exit_code = max(exit_code, code)
        if report is not None:
            reports.append(report)
            all_findings.extend(findings)

    output = _format_reports(reports, args.format, t)
    if output:
        print(output)
    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(output + "\n", encoding="utf-8")
        except OSError as error:
            print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
            exit_code = max(exit_code, EXIT_INPUT_ERROR)
    if exit_code == EXIT_OK and should_fail(all_findings, fail_on):
        return EXIT_CHECK_FAILED
    return exit_code


def _load_studio(workbook_name: str | None, t: Translator, with_diagnostics: bool = False):
    """Tableau Studio で開いているワークブックを読む。

    (終了コード, Workbook | None, /v0/workbook の情報, 診断) を返す。
    失敗したときはエラーを表示し、Workbook は None。
    """
    from .live.studio import StudioError, connect

    diagnostics = None
    try:
        client = connect(workbook=workbook_name)
        info = client.workbook()
        xml = client.document()
        if with_diagnostics:
            try:
                diagnostics = client.diagnostics()
            except StudioError:
                diagnostics = None
    except StudioError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_STUDIO_UNAVAILABLE, None, {}, None
    title = str(info.get("title") or "workbook")
    try:
        root = parse_workbook_xml_bytes(xml, f"{title}.twb", t)
        workbook = parse_workbook(root, source_file=f"{title}.twb")
    except TwbDocError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_PARSE_ERROR, None, info, None
    return EXIT_OK, workbook, info, diagnostics


_LOCATION_HELP = (
    "with --studio: the saved workbook (.twbx / .twb) that is open. Needed for a .twbx, "
    "because Tableau Studio reports only its temporary unpacked copy; notes.json, the "
    "history, .twbdoc.json and the catalog are kept next to / looked up from this file"
)


def _studio_location(info: dict, override: Path | None, t: Translator, what: str, then: str) -> Path | None:
    """--studio のワークブックの保存先 (隣のファイルの基準)。

    --location (override) があればそれ。.twbx の一時コピーで指定が無ければ、
    一時フォルダは使わずに案内を表示して None を返す。未保存のときも None。
    """
    from .live.location import is_temporary_location, saved_location, temporary_location_message

    location = saved_location(info.get("location"), override)
    if location is None and is_temporary_location(info.get("location")):
        title = str(info.get("title") or "")
        print(t("[注意] ", "[Note] ") + temporary_location_message(title, t, what, then), file=sys.stderr)
    return location


def _check_studio(workbook_name: str | None, config, t: Translator):
    code, workbook, info, diagnostics = _load_studio(workbook_name, t, with_diagnostics=True)
    if workbook is None:
        return code, None, ()
    title = str(info.get("title") or "workbook")
    sheet_names = {s.get("id", ""): s.get("name", "") for s in info.get("worksheets", []) or []}
    extra = studio_invalid_fields(diagnostics, sheet_names, t)
    findings = run_checks(workbook, t, extra, config)
    report = to_report_dict(title, findings, source="studio")
    report["unsaved"] = bool(info.get("unsavedChanges"))
    report["location"] = info.get("location")
    return EXIT_OK, report, findings


def _format_reports(reports: list[dict], fmt: str, t: Translator) -> str:
    if not reports:
        return ""
    if fmt == "json":
        if len(reports) == 1:
            return to_json(reports[0])
        return to_json({"reports": reports})
    if fmt == "md":
        return "\n".join(to_markdown(r, t) for r in reports)
    return "\n".join(to_text(r, t) for r in reports)


# --- export ----------------------------------------------------------------


def _export_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twbdoc export",
        description="Write the structure of a workbook (fields, calculated "
        "fields with lineage, where each is used, parameters, filters, "
        "actions) as JSON for tools such as the Tableau Agent.",
    )
    parser.add_argument("file", nargs="?", help="input file (.twbx / .twb)")
    parser.add_argument(
        "--studio",
        action="store_true",
        help="export the workbook open in Tableau Studio (unsaved edits included)",
    )
    parser.add_argument("--workbook", help="with --studio: pick the Tableau instance by workbook title/path")
    parser.add_argument("--format", choices=("json",), default="json")
    parser.add_argument("--output", "-o", type=Path, default=None, help="write to this file instead of stdout")
    parser.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    return parser


def export_main(argv: list[str]) -> int:
    from .live.location import is_temporary_location
    from .renderers.export_json import build_export

    args = _export_parser().parse_args(argv)
    t = get_translator(args.lang)
    if bool(args.file) == bool(args.studio):
        print(t("[エラー] ファイルか --studio のどちらか 1 つを指定してください。",
                "[Error] Give either one input file or --studio."), file=sys.stderr)
        return EXIT_INPUT_ERROR
    extra: dict = {}
    if args.studio:
        code, workbook, info, _ = _load_studio(args.workbook, t)
        if workbook is None:
            return code
        source = "studio"
        extra = {
            "unsaved": bool(info.get("unsavedChanges")),
            "location": info.get("location"),
            # .twbx を開くと location は展開した一時コピー (保存先ではない)
            "temporary_copy": is_temporary_location(info.get("location")),
        }
    else:
        path = Path(args.file)
        try:
            workbook = parse_workbook(load_workbook_xml(path, t), source_file=path.name)
        except InvalidFileError as error:
            print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
            return EXIT_INPUT_ERROR
        except Exception as error:  # noqa: BLE001
            print(f"{t('[エラー]', '[Error]')} {path.name}: {error}", file=sys.stderr)
            return EXIT_PARSE_ERROR
        source = "file"
    data = build_export(workbook, t, source=source, tool_version=__version__)
    data["workbook"].update(extra)
    output = json.dumps(data, ensure_ascii=False, indent=2)
    if args.output is None:
        print(output)
        return EXIT_OK
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    except OSError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    return EXIT_OK


# --- notes -----------------------------------------------------------------


def _notes_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twbdoc notes",
        description="Inspect or update the descriptions (notes.json) that the "
        "documentation includes. 'status' lists what has a description; "
        "'apply' merges a draft without overwriting descriptions written by people.",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("status", "apply"):
        p = sub.add_parser(name)
        p.add_argument("file", nargs="?", help="the workbook (.twbx / .twb)")
        p.add_argument("--studio", action="store_true", help="use the workbook open in Tableau Studio")
        p.add_argument("--workbook", help="with --studio: pick the Tableau instance by workbook title/path")
        p.add_argument("--location", type=Path, default=None, help=_LOCATION_HELP)
        p.add_argument("--notes", type=Path, default=None,
                       help="notes.json to use (default: <workbook>.twbdoc/notes.json next to the workbook)")
        p.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
        if name == "apply":
            p.add_argument("--draft", type=Path, required=True,
                           help="draft notes (same shape as notes.json; hashes are added for you)")
            p.add_argument("--dry-run", action="store_true", help="report what would change without saving")
            p.add_argument("--source", choices=("ai", "human"), default="ai",
                           help="who wrote the draft (default ai: descriptions written by "
                           "people are kept; human: overwrite and mark as written by people)")
    return parser


def notes_main(argv: list[str]) -> int:
    from .live.location import is_temporary_location, saved_location, temporary_location_message
    from .notes import (
        load_notes,
        merge_notes,
        notes_path_for,
        notes_status,
        parse_notes,
        save_notes,
    )

    args = _notes_parser().parse_args(argv)
    t = get_translator(args.lang)
    if bool(args.file) == bool(args.studio):
        print(t("[エラー] ファイルか --studio のどちらか 1 つを指定してください。",
                "[Error] Give either one input file or --studio."), file=sys.stderr)
        return EXIT_INPUT_ERROR
    if args.studio:
        code, workbook, info, _ = _load_studio(args.workbook, t)
        if workbook is None:
            return code
        location = saved_location(info.get("location"), args.location)
        notes_path = args.notes or (notes_path_for(location) if location else None)
        if notes_path is None and is_temporary_location(info.get("location")):
            # 一時フォルダに保存すると Tableau を閉じたときに消えるので、保存先を聞く
            message = temporary_location_message(
                str(info.get("title") or ""), t, t("notes.json の場所", "where notes.json goes"),
                t("一時フォルダには保存しません。", "It is not saved in the temporary folder."),
            )
            print(t("[エラー] ", "[Error] ") + message + "\n" + t(
                "  (notes.json を --notes で直接指定することもできます)",
                "  (Or give notes.json itself with --notes.)"), file=sys.stderr)
            return EXIT_INPUT_ERROR
        if notes_path is None:
            print(t("[エラー] ワークブックがまだ保存されていないため、notes.json の場所が決まりません。"
                    "先にワークブックを保存するか、--notes で指定してください。",
                    "[Error] The workbook has not been saved yet, so there is no place for "
                    "notes.json. Save the workbook first, or give --notes."), file=sys.stderr)
            return EXIT_INPUT_ERROR
    else:
        path = Path(args.file)
        try:
            workbook = parse_workbook(load_workbook_xml(path, t), source_file=path.name)
        except InvalidFileError as error:
            print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
            return EXIT_INPUT_ERROR
        except Exception as error:  # noqa: BLE001
            print(f"{t('[エラー]', '[Error]')} {path.name}: {error}", file=sys.stderr)
            return EXIT_PARSE_ERROR
        notes_path = args.notes or notes_path_for(path)
    try:
        existing = load_notes(notes_path, t)
        if args.action == "status":
            result = {"notes_file": str(notes_path), "exists": existing is not None,
                      **notes_status(existing, workbook)}
        else:
            try:
                draft_data = json.loads(args.draft.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as error:
                raise InvalidFileError(f"{args.draft}: {error}") from error
            draft = parse_notes(draft_data, t, str(args.draft))
            merged, report = merge_notes(existing, draft, workbook, source=args.source)
            if not args.dry_run:
                save_notes(notes_path, merged)
            result = {"notes_file": str(notes_path), "saved": not args.dry_run, **report}
    except InvalidFileError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    except OSError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return EXIT_OK


# --- review / fix-plan -----------------------------------------------------


def _target_parser(prog: str, description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument("file", nargs="?", help="the workbook (.twbx / .twb)")
    parser.add_argument("--studio", action="store_true", help="use the workbook open in Tableau Studio")
    parser.add_argument("--workbook", help="with --studio: pick the Tableau instance by workbook title/path")
    parser.add_argument("--location", type=Path, default=None, help=_LOCATION_HELP)
    parser.add_argument("--config", type=Path, default=None, help="path to .twbdoc.json")
    parser.add_argument("--catalog", type=Path, default=None, help=_CATALOG_HELP)
    parser.add_argument("--output", "-o", type=Path, default=None, help="write to this file instead of stdout")
    parser.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    return parser


def _load_checked(args, t: Translator):
    """ファイルか --studio のワークブックを読み、検査する。

    (終了コード, Workbook | None, 検出, 保存先のパス | None, 設定) を返す。
    """
    if bool(args.file) == bool(args.studio):
        print(t("[エラー] ファイルか --studio のどちらか 1 つを指定してください。",
                "[Error] Give either one input file or --studio."), file=sys.stderr)
        return EXIT_INPUT_ERROR, None, (), None, None
    if args.studio:
        code, workbook, info, diagnostics = _load_studio(args.workbook, t, with_diagnostics=True)
        if workbook is None:
            return code, None, (), None, None
        location = _studio_location(
            info, args.location, t,
            t("保存済みのファイル・履歴・設定・台帳の場所", "where the saved file, history, settings and catalog are"),
            t("比較の基準と履歴は使わず、設定と台帳はカレントフォルダから探します。",
              "The saved version and history are not used; settings and the catalog are "
              "looked up from the current folder."),
        )
        sheet_names = {s.get("id", ""): s.get("name", "") for s in info.get("worksheets", []) or []}
        extra = studio_invalid_fields(diagnostics, sheet_names, t)
    else:
        location = Path(args.file)
        try:
            workbook = parse_workbook(load_workbook_xml(location, t), source_file=location.name)
        except InvalidFileError as error:
            print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
            return EXIT_INPUT_ERROR, None, (), None, None
        except Exception as error:  # noqa: BLE001
            print(f"{t('[エラー]', '[Error]')} {location.name}: {error}", file=sys.stderr)
            return EXIT_PARSE_ERROR, None, (), None, None
        extra = ()
    try:
        config = load_config(args.config or find_config(location or Path.cwd()), t)
        config = _attach_catalog(config, args.catalog, location, t)
    except InvalidFileError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR, None, (), None, None
    findings = run_checks(workbook, t, extra, config)
    return EXIT_OK, workbook, findings, location, config


def _print_json(data: dict, output: Path | None, t: Translator) -> int:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if output is None:
        print(text)
        return EXIT_OK
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
    except OSError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    return EXIT_OK


def review_main(argv: list[str]) -> int:
    """公開前レビューの材料: 基準との差分、指摘の新規・解消・残り、Live CI の履歴。"""
    from .ci.review import read_history, review_report

    parser = _target_parser(
        "twbdoc review",
        "Compare the workbook with a base version (by default, for --studio, the "
        "saved file of the open workbook) and report the changes, new / resolved / "
        "remaining findings and the Live CI history, as JSON.",
    )
    parser.add_argument("--base", type=Path, default=None,
                        help="the version to compare with (default for --studio: the saved file)")
    args = parser.parse_args(argv)
    t = get_translator(args.lang)
    code, workbook, findings, location, config = _load_checked(args, t)
    if workbook is None:
        return code
    base_path = args.base
    if base_path is None and args.studio and location is not None and location.is_file():
        base_path = location
    base = base_findings = None
    if base_path is not None:
        try:
            base = parse_workbook(load_workbook_xml(base_path, t), source_file=base_path.name)
        except InvalidFileError as error:
            print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
            return EXIT_INPUT_ERROR
        except Exception as error:  # noqa: BLE001
            print(f"{t('[エラー]', '[Error]')} {base_path.name}: {error}", file=sys.stderr)
            return EXIT_PARSE_ERROR
        base_findings = run_checks(base, t, (), config)
    history = []
    if location is not None:
        history = read_history(location.parent / f"{location.stem}.twbdoc" / "history.jsonl")
    data = review_report(workbook, findings, base, base_findings, history, t)
    data["base_file"] = None if base_path is None else str(base_path)
    return _print_json(data, args.output, t)


def fix_plan_main(argv: list[str]) -> int:
    """まとめて直せる指摘 (コメント・命名・直書きの数値) を、直す単位ごとに JSON で出す。"""
    from .ci.plan import fix_plan

    parser = _target_parser(
        "twbdoc fix-plan",
        "Group the findings that can be fixed together (uncommented formulas, "
        "names, hard-coded numbers by value) with the internal names, data "
        "sources and formulas needed to fix them, as JSON.",
    )
    args = parser.parse_args(argv)
    t = get_translator(args.lang)
    code, workbook, findings, _, config = _load_checked(args, t)
    if workbook is None:
        return code
    data = fix_plan(workbook, findings, config)
    data["workbook"] = workbook.meta.source_file
    return _print_json(data, args.output, t)


# --- catalog ---------------------------------------------------------------


def _catalog_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twbdoc catalog",
        description="Work with the catalog of metrics, dimensions and terms "
        "(twbdoc-catalog.json) shared by the workbooks in a project. 'scan' "
        "compares workbooks with each other and with the catalog; 'apply' merges "
        "a draft (entries written by people are kept, and only people can certify "
        "or deprecate); 'status' counts the entries by status; 'verify' records a "
        "comparison of values between Tableau and the replacement (for example a "
        "warehouse); 'export' writes the certified metrics as dbt Semantic Layer YAML "
        "for review in a pull request (twbdoc never writes to the warehouse).",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("scan")
    scan.add_argument("paths", nargs="+", help="workbooks (.twbx / .twb) or folders to search")
    scan.add_argument("--catalog", type=Path, default=None, help=_CATALOG_HELP)
    scan.add_argument("--config", type=Path, default=None, help="path to .twbdoc.json")
    scan.add_argument("--format", choices=("text", "json", "md"), default="text")
    scan.add_argument("--fail-on", choices=FAIL_ON_CHOICES, default=None,
                      help="exit with 5 when a finding at this severity or above exists")
    scan.add_argument("--output", "-o", type=Path, default=None, help="also write the report to this file")
    scan.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    apply = sub.add_parser("apply")
    drafts = apply.add_mutually_exclusive_group(required=True)
    drafts.add_argument("--draft", type=Path, help="draft entries (same shape as the catalog)")
    drafts.add_argument("--from-notes", type=Path,
                        help="import the glossary of a notes.json as terms")
    apply.add_argument("--catalog", type=Path, default=None,
                       help="the catalog to update (default: the one found from the current "
                       "folder, else ./twbdoc-catalog.json)")
    apply.add_argument("--source", choices=("ai", "human"), default="ai",
                       help="who wrote the draft (default ai: entries written by people are "
                       "kept and certified / deprecated cannot be set; human: overwrite)")
    apply.add_argument("--dry-run", action="store_true", help="report what would change without saving")
    apply.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    status = sub.add_parser("status")
    status.add_argument("--catalog", type=Path, default=None, help=_CATALOG_HELP)
    status.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    find = sub.add_parser("find")
    find.add_argument("query", nargs="?", default="", help="a name, synonym or words in the definition")
    find.add_argument("--formula", default="", help="a formula (display names) to look up")
    find.add_argument("--limit", type=int, default=10)
    find.add_argument("--catalog", type=Path, default=None, help=_CATALOG_HELP)
    find.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    verify = sub.add_parser("verify")
    verify.add_argument("id", help="the catalog entry id")
    verify.add_argument("--tableau-value", type=float, required=True,
                        help="the value from the calculated field in Tableau")
    verify.add_argument("--target-value", type=float, required=True,
                        help="the value from the replacement (for example the warehouse metric)")
    verify.add_argument("--condition", required=True,
                        help="the condition both values were computed under "
                        "(dimensions, filters, period)")
    verify.add_argument("--target", default="", help="what was compared against (for example dbt: gross_margin)")
    verify.add_argument("--from-workbook", default="", help="the workbook the Tableau value came from")
    verify.add_argument("--tolerance", type=float, default=1e-9,
                        help="relative tolerance for a match (default 1e-9)")
    verify.add_argument("--source", choices=("ai", "human"), default="ai",
                        help="who recorded the comparison (default ai)")
    verify.add_argument("--date", default="", help="date of the comparison (default today, YYYY-MM-DD)")
    verify.add_argument("--catalog", type=Path, default=None, help=_CATALOG_HELP)
    verify.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    export = sub.add_parser("export")
    export.add_argument("--format", choices=("dbt",), default="dbt")
    export.add_argument("--model", required=True, help="the dbt model the metrics are defined on")
    export.add_argument("--time-dimension", default="",
                        help="the model's time dimension (defaults.agg_time_dimension)")
    export.add_argument("--columns", default=None,
                        help="a JSON file mapping Tableau field names to SQL columns, or the JSON itself, "
                        'e.g. {"Sales": "sales_amount"}')
    export.add_argument("--require-verified", action="store_true",
                        help="export only metrics whose latest value comparison matched")
    export.add_argument("--output", "-o", type=Path, default=None, help="write the YAML to this file")
    export.add_argument("--catalog", type=Path, default=None, help=_CATALOG_HELP)
    export.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    for p in (apply, status, find, verify, export):
        p.add_argument("--studio", action="store_true",
                       help="look for the catalog from the folder of the workbook open in "
                       "Tableau Studio (used by the Tableau Agent skills)")
        p.add_argument("--workbook", help="with --studio: pick the Tableau instance by workbook title/path")
        p.add_argument("--location", type=Path, default=None, help=_LOCATION_HELP)
    return parser


def _catalog_start(args, t: Translator) -> tuple[int, Path | None]:
    """台帳を探し始めるフォルダ。--studio なら開いているワークブックの保存先、それ以外はカレント。

    (終了コード, フォルダ) を返す。Studio のワークブックが未保存ならフォルダは None、
    Studio に接続できなければ終了コード 6。.twbx の一時コピーで --location が無いときも
    フォルダは None (一時フォルダからは探さない)。
    """
    if not getattr(args, "studio", False):
        return EXIT_OK, Path.cwd()
    from .live.studio import StudioError, connect

    try:
        info = connect(workbook=args.workbook).workbook()
    except StudioError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_STUDIO_UNAVAILABLE, None
    location = _studio_location(
        info, args.location, t, t("台帳の場所", "where the catalog is"),
        t("台帳はカレントフォルダから探します。", "The catalog is looked up from the current folder."),
    )
    return EXIT_OK, location.parent if location else None


def _catalog_not_found(t: Translator) -> int:
    print(t("[エラー] 台帳 (twbdoc-catalog.json) が見つかりません。ワークブックのフォルダか、"
            "その上のフォルダに置くか、--catalog で指定してください。",
            "[Error] The catalog (twbdoc-catalog.json) was not found. Put it in the "
            "workbook's folder or a folder above it, or give --catalog."), file=sys.stderr)
    return EXIT_INPUT_ERROR


def catalog_main(argv: list[str]) -> int:
    args = _catalog_parser().parse_args(argv)
    t = get_translator(args.lang)
    try:
        if args.action == "scan":
            return _catalog_scan(args, t)
        if args.action == "apply":
            return _catalog_apply(args, t)
        if args.action == "find":
            return _catalog_find(args, t)
        if args.action == "verify":
            return _catalog_verify(args, t)
        if args.action == "export":
            return _catalog_export(args, t)
        return _catalog_status(args, t)
    except InvalidFileError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    except OSError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR


def _collect_workbooks(paths: list[str]) -> list[tuple[str, Path]]:
    """ファイルはそのまま、フォルダは配下の .twb / .twbx を探す。ラベルはフォルダからの相対パス。"""
    found: list[tuple[str, Path]] = []
    for name in paths:
        path = Path(name)
        if path.is_dir():
            files = sorted(
                p for p in path.rglob("*")
                if p.is_file() and p.suffix.lower() in (".twb", ".twbx")
            )
            found.extend((p.relative_to(path).as_posix(), p) for p in files)
        else:
            found.append((path.name, path))
    return found


def _catalog_scan(args, t: Translator) -> int:
    from .catalog import find_catalog, load_catalog
    from .ci.catalog_rules import scan_report
    from .ci.report import scan_to_markdown, scan_to_text

    start = Path(args.paths[0])
    config = load_config(args.config or find_config(start), t)
    catalog_path = args.catalog or find_catalog(start)
    catalog = load_catalog(catalog_path, t) if catalog_path else None
    workbooks: list = []
    errors: list[dict] = []
    exit_code = EXIT_OK
    files = _collect_workbooks(args.paths)
    if not files:
        print(t("[エラー] ワークブック (.twbx / .twb) が見つかりません。",
                "[Error] No workbooks (.twbx / .twb) were found."), file=sys.stderr)
        return EXIT_INPUT_ERROR
    for label, path in files:
        try:
            workbooks.append((label, parse_workbook(load_workbook_xml(path, t), source_file=path.name)))
        except InvalidFileError as error:
            errors.append({"workbook": label, "error": str(error)})
            exit_code = max(exit_code, EXIT_INPUT_ERROR)
        except Exception as error:  # noqa: BLE001
            errors.append({"workbook": label, "error": str(error)})
            exit_code = max(exit_code, EXIT_PARSE_ERROR)
    report, findings = scan_report(workbooks, catalog, t, config, errors)
    if args.format == "json":
        output = json.dumps(report, ensure_ascii=False, indent=2)
    elif args.format == "md":
        output = scan_to_markdown(report, t)
    else:
        output = scan_to_text(report, t)
    print(output)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    if exit_code == EXIT_OK and should_fail(findings, args.fail_on or config.fail_on):
        return EXIT_CHECK_FAILED
    return exit_code


def _catalog_apply(args, t: Translator) -> int:
    from .catalog import (
        CATALOG_FILE_NAME,
        Catalog,
        draft_from_notes,
        find_catalog,
        load_catalog,
        merge_catalog,
        parse_catalog,
        save_catalog,
    )
    from .notes import load_notes

    code, start = _catalog_start(args, t)
    if code != EXIT_OK:
        return code
    path = args.catalog or find_catalog(start or Path.cwd())
    if path is None and start is None:
        # 未保存のワークブックでは、台帳を作る場所が決まらない
        print(t("[エラー] ワークブックの保存先が分からないため、台帳の場所が決まりません。"
                "先にワークブックを保存するか (.twbx なら --location でそのパスを指定)、"
                "--catalog で指定してください。",
                "[Error] The workbook's saved location is unknown, so there is no place for the "
                "catalog. Save the workbook first (for a .twbx, give its path with --location), "
                "or give --catalog."), file=sys.stderr)
        return EXIT_INPUT_ERROR
    path = path or start / CATALOG_FILE_NAME
    existing = load_catalog(path, t) if path.is_file() else None
    if args.draft is not None:
        try:
            data = json.loads(args.draft.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise InvalidFileError(f"{args.draft}: {error}") from error
        drafts = [(args.source, parse_catalog(data, t, str(args.draft), strict=False))]
    else:
        notes = load_notes(args.from_notes, t)
        if notes is None:
            raise InvalidFileError(
                t(f"説明ファイルが見つかりません: {args.from_notes}",
                  f"The notes file was not found: {args.from_notes}")
            )
        # 用語ごとの出典 (ai / human) を保つ。--source human なら人の確認済みとして扱う
        by_source = draft_from_notes(notes)
        if args.source == "human":
            merged_draft = tuple(e for c in by_source.values() for e in c.entries)
            drafts = [("human", Catalog(merged_draft))]
        else:
            drafts = list(by_source.items())
    merged = existing
    report: dict[str, list] = {"added": [], "updated": [], "skipped_human": [], "rejected": []}
    for source, draft in drafts:
        merged, part = merge_catalog(merged, draft, source=source)
        for key, values in part.items():
            report[key].extend(values)
    merged = merged or Catalog()
    if not args.dry_run:
        save_catalog(path, merged)
    result = {"catalog": str(path), "saved": not args.dry_run, **report}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return EXIT_OK


def _catalog_status(args, t: Translator) -> int:
    from .catalog import catalog_status, find_catalog, load_catalog

    code, start = _catalog_start(args, t)
    if code != EXIT_OK:
        return code
    path = args.catalog or find_catalog(start or Path.cwd())
    if path is None or not path.is_file():
        return _catalog_not_found(t)
    print(json.dumps(catalog_status(load_catalog(path, t)), ensure_ascii=False, indent=2))
    return EXIT_OK


def _catalog_verify(args, t: Translator) -> int:
    """数値の突き合わせの結果を台帳の項目に記録する。一致しなければ終了コード 5。"""
    from dataclasses import replace
    from datetime import date

    from .catalog import Verification, find_catalog, load_catalog, save_catalog, values_match

    code, start = _catalog_start(args, t)
    if code != EXIT_OK:
        return code
    path = args.catalog or find_catalog(start or Path.cwd())
    if path is None or not path.is_file():
        return _catalog_not_found(t)
    catalog = load_catalog(path, t)
    entry = catalog.get(args.id)
    if entry is None:
        print(t(f"[エラー] 台帳に項目がありません: {args.id}",
                f"[Error] No catalog entry: {args.id}"), file=sys.stderr)
        return EXIT_INPUT_ERROR
    matched = values_match(args.tableau_value, args.target_value, args.tolerance)
    record = Verification(
        date=args.date or date.today().isoformat(),
        condition=args.condition.strip(),
        tableau_value=args.tableau_value,
        target_value=args.target_value,
        matched=matched,
        target=args.target.strip(),
        source=args.source,
        workbook=args.from_workbook.strip(),
    )
    updated = replace(entry, verifications=(*entry.verifications, record))
    entries = tuple(updated if e.id == entry.id else e for e in catalog.entries)
    save_catalog(path, replace(catalog, entries=entries))
    result = {
        "catalog": str(path),
        "id": entry.id,
        "matched": matched,
        "difference": args.target_value - args.tableau_value,
        "verification": record.to_dict(),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return EXIT_OK if matched else EXIT_CHECK_FAILED


def _catalog_export(args, t: Translator) -> int:
    """認定済みの指標を dbt Semantic Layer の YAML に書き出す (PR でレビューする雛形)。"""
    from .catalog import find_catalog, load_catalog
    from .semantic import exportable_metrics, to_dbt_yaml

    code, start = _catalog_start(args, t)
    if code != EXIT_OK:
        return code
    path = args.catalog or find_catalog(start or Path.cwd())
    if path is None or not path.is_file():
        return _catalog_not_found(t)
    columns: dict[str, str] = {}
    if args.columns is not None:
        # "{" で始まる値は JSON そのもの、それ以外は JSON ファイルのパスとして読む
        try:
            if args.columns.lstrip().startswith("{"):
                columns = json.loads(args.columns)
            else:
                columns = json.loads(Path(args.columns).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise InvalidFileError(f"{args.columns}: {error}") from error
        if not isinstance(columns, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in columns.items()
        ):
            raise InvalidFileError(
                t(f"列の対応表は {{\"フィールド名\": \"列\"}} の形にしてください: {args.columns}",
                  f"The column mapping must be {{\"field name\": \"column\"}}: {args.columns}")
            )
    metrics, skipped = exportable_metrics(
        load_catalog(path, t), columns, args.require_verified, t
    )
    output = to_dbt_yaml(metrics, args.model, args.time_dimension, t)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)
    for item in skipped:
        print(t(f"[スキップ] {item['id']}: {item['reason']}",
                f"[Skipped] {item['id']}: {item['reason']}"), file=sys.stderr)
    if args.output is not None:
        print(t(f"指標 {len(metrics)} 件を書き出しました: {args.output}",
                f"Wrote {len(metrics)} metrics: {args.output}"), file=sys.stderr)
    return EXIT_OK


def _catalog_find(args, t: Translator) -> int:
    """計算を書く前に、合意済みの定義が台帳に無いかを探す (Agent 版のスキルが使う)。"""
    from .catalog import find_catalog, load_catalog
    from .ci.catalog_rules import search_catalog

    if not args.query and not args.formula:
        print(t("[エラー] 探す語か --formula を指定してください。",
                "[Error] Give words to look for, or --formula."), file=sys.stderr)
        return EXIT_INPUT_ERROR
    code, start = _catalog_start(args, t)
    if code != EXIT_OK:
        return code
    path = args.catalog or find_catalog(start or Path.cwd())
    if path is None or not path.is_file():
        return _catalog_not_found(t)
    catalog = load_catalog(path, t)
    matches = search_catalog(catalog, args.query, args.formula, args.limit)
    result = {
        "catalog": str(path),
        "query": args.query,
        "formula": args.formula,
        "certified_match": any(m["status"] == "certified" for m in matches),
        "matches": matches,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return EXIT_OK


# --- watch -----------------------------------------------------------------


def _watch_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twbdoc watch",
        description="Watch the workbook being edited in Tableau Studio (or a "
        "saved file) and keep the documentation and CI findings up to date "
        "on a local dashboard.",
    )
    parser.add_argument("file", nargs="?", help="watch this saved .twb/.twbx instead of Tableau Studio")
    parser.add_argument("--workbook", help="pick the Tableau instance by workbook title/path")
    parser.add_argument("--location", type=Path, default=None,
                        help="the saved workbook (.twbx / .twb) open in Tableau Studio. Needed for a "
                        ".twbx, because Studio reports only its temporary unpacked copy; notes.json, "
                        "the outputs and the catalog are kept next to / looked up from this file")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--out", type=Path, default=None,
                        help="output folder for spec.md / findings.json / history.jsonl "
                        "(default: <workbook>.twbdoc next to the workbook)")
    parser.add_argument("--no-output", action="store_true", help="do not write files; dashboard only")
    parser.add_argument("--interval", type=float, default=2.0, help="seconds between polls")
    parser.add_argument("--doc-interval", type=float, default=5.0,
                        help="max seconds between full workbook XML reads")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--catalog", type=Path, default=None,
                        help="path to twbdoc-catalog.json (default: searched from the "
                        "workbook's folder up to the root; re-read when it changes)")
    parser.add_argument("--open", action="store_true", help="open the dashboard in the browser")
    parser.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    return parser


def watch_main(argv: list[str]) -> int:
    from .live.runner import LiveRunner, default_out_dir
    from .live.server import LiveServer
    from .live.source import FileSource, StudioSource

    args = _watch_parser().parse_args(argv)
    t = get_translator(args.lang)
    try:
        start = Path(args.file) if args.file else (args.location or Path.cwd())
        config = load_config(args.config or find_config(start), t)
    except InvalidFileError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    if args.file and args.location:
        print(t("[エラー] --location は Tableau Studio を監視するときだけ指定できます。",
                "[Error] --location is only for watching Tableau Studio."), file=sys.stderr)
        return EXIT_INPUT_ERROR
    if args.file:
        source = FileSource(Path(args.file), t)
    else:
        source = StudioSource(workbook=args.workbook, doc_interval=args.doc_interval)
    out_dir = None if args.no_output else (args.out or default_out_dir)
    runner = LiveRunner(
        source, out_dir, config, t, interval=args.interval, catalog_path=args.catalog,
        location=args.location,
    )
    try:
        server = LiveServer(runner, port=args.port)
    except OSError as error:
        print(f"{t('[エラー]', '[Error]')} port {args.port}: {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    server.start()
    print(t(f"[監視中] ダッシュボード: {server.url}  (Ctrl+C で終了)",
            f"[Watching] Dashboard: {server.url}  (Ctrl+C to stop)"))
    if args.open:
        webbrowser.open(server.url)
    try:
        last_error = None
        last_notice = ""
        while not runner.stopped:
            runner.tick()
            state = runner.snapshot_state()
            if state["notice"] and state["notice"] != last_notice:
                print(f"{t('[注意]', '[Note]')} {state['notice']}", file=sys.stderr)
            last_notice = state["notice"]
            error = state["error"] or state["status"].get("error")
            if error and error != last_error:
                print(f"{t('[待機]', '[Waiting]')} {error}", file=sys.stderr)
                if not args.file:
                    print(
                        t(
                            "  保存済みのワークブックを監視する場合: "
                            "python -m twbdoc watch <ファイル.twbx> "
                            "(または live_ci.bat にファイルをドロップ)",
                            "  To watch a saved workbook instead: "
                            "python -m twbdoc watch <file.twbx> "
                            "(or drop the file on live_ci.bat)",
                        ),
                        file=sys.stderr,
                    )
            last_error = error
            runner.wait(runner.interval)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return EXIT_OK
