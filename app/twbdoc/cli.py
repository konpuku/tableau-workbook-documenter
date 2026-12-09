"""コマンドラインインターフェース。

使い方:
    python -m twbdoc <file.twbx> [<file2.twb> ...] [--output <dir>] [--lang ja|en]
    python -m twbdoc check <file.twbx | --studio> [--format json] [--fail-on warning]
    python -m twbdoc export <file.twbx | --studio> [--output <file.json>]
    python -m twbdoc notes status|apply <file.twbx | --studio> [--draft <draft.json>]
    python -m twbdoc review <file.twbx | --studio> [--base <old.twbx>]
    python -m twbdoc fix-plan <file.twbx | --studio>
    python -m twbdoc watch [<file.twbx>] [--port 8765] [--open]
    python -m twbdoc studio-status

各入力ファイルと同じフォルダ (または --output 指定先) に
「<ファイル名>_Documentation_yyyymmdd」フォルダを作成し、その中に
設計書 (Markdown / HTML) とダッシュボードの画像 (images サブフォルダ) を
出力する。出力言語は実行環境から自動判定する (--lang で上書き可)。
"""

from __future__ import annotations

import argparse
import base64
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from . import __version__
from .commands import SUBCOMMANDS, run_subcommand
from .errors import InvalidFileError, ParseError, TwbDocError
from .i18n import LANGUAGE_CHOICES, Translator, get_translator
from .loader import load_workbook_xml
from .model import Workbook
from .notes import Notes, load_notes, notes_path_for
from .parsers import parse_workbook
from .renderers import render
from .renderers.html import render_html
from .renderers.layout_svg import render_layout_svg
from .renderers.markdown import build_caption_map
from .ci.config import find_config
from .sampler import collect_samples
from .theme import load_theme_settings
from .thumbnails import extract_thumbnails, safe_filename

EXIT_OK = 0
EXIT_PARSE_ERROR = 1
EXIT_INPUT_ERROR = 2

# 出力フォルダ・ファイル名は言語によらず英語で統一する
# (文字化け・パス長の問題を避けるため)
OUTPUT_SUFFIX = "_Documentation"
IMAGES_DIR_NAME = "images"


def main(argv: list[str] | None = None) -> int:
    """エントリポイント。成功 0 / 解析エラー 1 / 入力エラー 2 を返す。"""
    _configure_stdout()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in SUBCOMMANDS:
        return run_subcommand(argv)
    args = _parse_args(argv)
    t = get_translator(args.lang)
    exit_code = EXIT_OK
    for input_path in args.files:
        code = _process_file(
            Path(input_path), args.output, args.no_sample, t
        )
        exit_code = max(exit_code, code)
    return exit_code


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="twbdoc",
        description=(
            "Generate documentation (Markdown / HTML) from a Tableau "
            "workbook (.twbx / .twb)."
        ),
    )
    parser.add_argument("files", nargs="+", help="input files (.twbx / .twb)")
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="where to create the documentation folder "
        "(default: next to the input file)",
    )
    parser.add_argument(
        "--no-sample",
        action="store_true",
        help="skip reading sample values from the bundled data",
    )
    parser.add_argument(
        "--lang",
        choices=LANGUAGE_CHOICES,
        default="auto",
        help="output language (default: auto-detect from the environment)",
    )
    parser.add_argument(
        "--version", action="version", version=f"twbdoc {__version__}"
    )
    return parser.parse_args(argv)


def _process_file(
    input_path: Path,
    output_dir: Path | None,
    no_sample: bool = False,
    t: Translator | None = None,
) -> int:
    t = t or get_translator()
    try:
        generated_at = datetime.now()
        # 画面のテーマ (.twbdoc.json の theme)。設定ファイルが無ければ既定 (OS に合わせる)
        theme = load_theme_settings(find_config(input_path), t)
        root = load_workbook_xml(input_path, t)
        workbook = parse_workbook(root, source_file=input_path.name)
        samples = None if no_sample else collect_samples(input_path, t)
        doc_dir = _resolve_output_dir(input_path, output_dir, generated_at)
        workbook = _attach_dashboard_images(
            workbook, extract_thumbnails(root), doc_dir
        )
        workbook = _attach_layout_images(workbook, doc_dir, t)
        markdown = render(
            workbook,
            generated_at=generated_at,
            samples=samples,
            t=t,
            notes=_load_notes_or_warn(notes_path_for(input_path), t),
        )
        output_path = doc_dir / f"{input_path.stem}{OUTPUT_SUFFIX}.md"
        _write_output(output_path, markdown, t=t)
        html = render_html(
            markdown,
            title=f"{input_path.stem} " + t("設計書", "Documentation"),
            load_image=_image_loader(doc_dir),
            t=t,
            theme=theme,
        )
        _write_output(
            doc_dir / f"{input_path.stem}{OUTPUT_SUFFIX}.html",
            html,
            encoding="utf-8",
            t=t,
        )
    except (InvalidFileError, ParseError, TwbDocError) as error:
        print(f"{t('[エラー]', '[Error]')} {error}", file=sys.stderr)
        if isinstance(error, InvalidFileError):
            return EXIT_INPUT_ERROR
        return EXIT_PARSE_ERROR
    except Exception as error:  # 想定外の例外もトレースバックを見せず報告する
        print(
            f"{t('[エラー]', '[Error]')} "
            + t(
                f"予期しないエラーが発生しました ({input_path.name}): ",
                f"An unexpected error occurred ({input_path.name}): ",
            )
            + f"{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return EXIT_PARSE_ERROR
    print(f"{t('[完了]', '[Done]')} {input_path.name} -> {output_path}")
    return EXIT_OK


def _load_notes_or_warn(path: Path, t: Translator) -> Notes | None:
    """notes.json を読む。壊れていても設計書は作れるよう、警告だけ出して無視する。"""
    try:
        return load_notes(path, t)
    except InvalidFileError as error:
        print(f"{t('[警告]', '[Warning]')} {error}", file=sys.stderr)
        return None


def _resolve_output_dir(
    input_path: Path, output_dir: Path | None, generated_at: datetime
) -> Path:
    """設計書一式を格納する日付付きフォルダのパスを返す。"""
    base = output_dir if output_dir is not None else input_path.parent
    date_label = generated_at.strftime("%Y%m%d")
    return base / f"{input_path.stem}{OUTPUT_SUFFIX}_{date_label}"


def _attach_dashboard_images(
    workbook: Workbook,
    thumbnails: dict[str, bytes],
    doc_dir: Path,
    t: Translator | None = None,
) -> Workbook:
    """ダッシュボードのサムネイル PNG を書き出し、image_path を設定する。

    サムネイルが無いダッシュボードはそのまま (画像なしで) 出力する。
    """
    if not workbook.dashboards or not thumbnails:
        return workbook
    used_names: set[str] = set()
    dashboards = []
    for dashboard in workbook.dashboards:
        data = thumbnails.get(dashboard.name)
        if data is None:
            dashboards.append(dashboard)
            continue
        filename = _unique_filename(safe_filename(dashboard.name), used_names)
        _write_image(doc_dir / IMAGES_DIR_NAME / filename, data, t)
        dashboards.append(
            replace(dashboard, image_path=f"{IMAGES_DIR_NAME}/{filename}")
        )
    return replace(workbook, dashboards=tuple(dashboards))


def _attach_layout_images(
    workbook: Workbook, doc_dir: Path, t: Translator | None = None
) -> Workbook:
    """ダッシュボードごとのレイアウト簡略図 (SVG) を書き出してパスを設定する。"""
    if not workbook.dashboards:
        return workbook
    translator = t or get_translator()
    caption_map = build_caption_map(workbook)
    used_names: set[str] = set()
    dashboards = []
    for dashboard in workbook.dashboards:
        svg = render_layout_svg(dashboard, caption_map, translator)
        if svg is None:
            dashboards.append(dashboard)
            continue
        filename = _unique_filename(
            f"layout_{safe_filename(dashboard.name)}", used_names, suffix=".svg"
        )
        _write_image(
            doc_dir / IMAGES_DIR_NAME / filename,
            svg.encode("utf-8"),
            translator,
        )
        dashboards.append(
            replace(dashboard, layout_image_path=f"{IMAGES_DIR_NAME}/{filename}")
        )
    return replace(workbook, dashboards=tuple(dashboards))


def _unique_filename(
    base: str, used_names: set[str], suffix: str = ".png"
) -> str:
    """サニタイズ後の名前衝突を連番で回避する。"""
    candidate = f"{base}{suffix}"
    counter = 2
    while candidate in used_names:
        candidate = f"{base}_{counter}{suffix}"
        counter += 1
    used_names.add(candidate)
    return candidate


def _write_image(
    path: Path, data: bytes, t: Translator | None = None
) -> None:
    translator = t or get_translator()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError as error:
        raise InvalidFileError(
            translator(
                f"画像ファイルを書き込めません: {path} ({error})",
                f"Cannot write the image file: {path} ({error})",
            )
        ) from error


_IMAGE_MIME_TYPES = {".png": "image/png", ".svg": "image/svg+xml"}


def _image_loader(doc_dir: Path):
    """HTML 埋め込み用に相対画像パスを data URI へ変換するローダー。"""

    def load(src: str) -> str | None:
        mime = _IMAGE_MIME_TYPES.get(Path(src).suffix.lower())
        if mime is None:
            return None
        try:
            data = (doc_dir / src).read_bytes()
        except OSError:
            return None
        return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    return load


def _write_output(
    output_path: Path,
    content: str,
    encoding: str = "utf-8-sig",
    t: Translator | None = None,
) -> None:
    translator = t or get_translator()
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding=encoding)
    except OSError as error:
        raise InvalidFileError(
            translator(
                f"出力ファイルを書き込めません: {output_path} ({error})",
                f"Cannot write the output file: {output_path} ({error})",
            )
        ) from error


def _configure_stdout() -> None:
    """cp932 コンソールでも文字化けしないよう UTF-8 に再設定する。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
