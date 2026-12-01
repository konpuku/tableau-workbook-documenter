"""サブコマンド `check` (CI チェック)・`export` (構造の JSON)・`watch` (ライブ監視)。

    python -m twbdoc check book.twbx [--format text|json|md] [--fail-on warning]
    python -m twbdoc check --studio --format json      # 編集中のワークブックを検査
    python -m twbdoc export book.twbx [--output book.json]
    python -m twbdoc export --studio                    # 編集中のワークブックの構造
    python -m twbdoc notes status book.twbx             # 説明 (notes.json) の有無・古さ
    python -m twbdoc notes apply --draft d.json --studio  # 説明の下書きを結合して保存
    python -m twbdoc review --studio                    # 保存済みとの差分・指摘の新規/解消/残り
    python -m twbdoc fix-plan --studio                  # まとめて直せる指摘を直す単位ごとに
    python -m twbdoc watch                              # Tableau Studio を監視
    python -m twbdoc watch book.twbx                    # 保存済みファイルを監視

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

SUBCOMMANDS = ("check", "export", "notes", "review", "fix-plan", "watch", "studio-status")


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
    if command == "studio-status":
        return studio_status_main(rest)
    return watch_main(rest)


# --- studio-status -----------------------------------------------------------


def studio_status_main(argv: list[str]) -> int:
    """Tableau Studio に接続できるかを JSON で返す (接続できれば 0、できなければ 6)。

    live_ci.ps1 が Studio 監視とファイル監視のどちらで起動するかの判定に使う。
    """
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
    parser.add_argument("--output", "-o", type=Path, default=None, help="also write the report to this file")
    parser.add_argument("--lang", choices=LANGUAGE_CHOICES, default="auto")
    return parser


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
        config_path = args.config or find_config(Path(args.files[0]) if args.files else Path.cwd())
        config = load_config(config_path, t)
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
        extra = {"unsaved": bool(info.get("unsavedChanges")), "location": info.get("location")}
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
        location = info.get("location")
        notes_path = args.notes or (notes_path_for(Path(location)) if location else None)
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
    parser.add_argument("--config", type=Path, default=None, help="path to .twbdoc.json")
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
        location = Path(info["location"]) if info.get("location") else None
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
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--out", type=Path, default=None,
                        help="output folder for spec.md / findings.json / history.jsonl "
                        "(default: <workbook>.twbdoc next to the workbook)")
    parser.add_argument("--no-output", action="store_true", help="do not write files; dashboard only")
    parser.add_argument("--interval", type=float, default=2.0, help="seconds between polls")
    parser.add_argument("--doc-interval", type=float, default=5.0,
                        help="max seconds between full workbook XML reads")
    parser.add_argument("--config", type=Path, default=None)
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
        config = load_config(args.config or find_config(Path(args.file) if args.file else Path.cwd()), t)
    except InvalidFileError as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    if args.file:
        source = FileSource(Path(args.file), t)
    else:
        source = StudioSource(workbook=args.workbook, doc_interval=args.doc_interval)
    out_dir = None if args.no_output else (args.out or default_out_dir)
    runner = LiveRunner(source, out_dir, config, t, interval=args.interval)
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
        while not runner.stopped:
            runner.tick()
            state = runner.snapshot_state()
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
