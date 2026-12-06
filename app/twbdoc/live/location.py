"""Tableau Studio で開いているワークブックの保存先 (隣に置くファイルの基準) を決める。

twbdoc はワークブックの隣に notes.json・history.jsonl などを置き、設定 (.twbdoc.json) と
台帳 (twbdoc-catalog.json) もワークブックのフォルダから探す。Studio では保存先を
External Client API の GET /v0/workbook の location から知る。

ただし .twbx を開いたとき、location は展開した一時コピー
(例: %LOCALAPPDATA%\\Temp\\TableauTemp\\<数字>\\<名前>.twb) で、元の .twbx のパスは
API のどこにも無い。一時フォルダは Tableau を閉じると消えるので、そこには書かない。
保存先は --location で指定してもらい、指定が無ければ「分からない」として扱う。
カレントなどにある <タイトル>.twbx は候補として案内するだけで、黙って使わない。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..i18n import Translator

# .twbx を展開する Tableau の一時フォルダの名前 (大文字小文字は区別しない)
TABLEAU_TEMP_DIR = "TableauTemp"

WORKBOOK_SUFFIXES = (".twbx", ".twb")

# 「マイ Tableau リポジトリ」の名前 (英語版 / 日本語版)
_REPOSITORY_NAMES = ("My Tableau Repository", "マイ Tableau リポジトリ")


def is_temporary_location(location: str | os.PathLike | None) -> bool:
    """Studio の location が .twbx を展開した一時コピー (TableauTemp 配下) か。

    Studio が返すのは Windows のパスなので、どの OS でも \\ と / の両方で区切って調べる。
    """
    if not location:
        return False
    parts = [p for p in re.split(r"[\\/]+", str(location)) if p]
    return any(p.casefold() == TABLEAU_TEMP_DIR.casefold() for p in parts[:-1])


def saved_location(location: str | None, override: Path | None = None) -> Path | None:
    """隣に notes.json などを置く基準のワークブック。

    override (--location) があればそれ。無ければ Studio の location だが、
    未保存 (None) と .twbx の一時コピーのときは分からないので None。
    """
    if override is not None:
        return Path(override)
    if not location or is_temporary_location(location):
        return None
    return Path(location)


def _candidate_folders() -> list[Path]:
    folders = [Path.cwd()]
    home = Path.home()
    for documents in (home / "Documents", home / "OneDrive" / "Documents"):
        for name in _REPOSITORY_NAMES:
            folders.append(documents / name / "Workbooks")
    return folders


def location_candidates(title: str, folders: list[Path] | None = None) -> list[Path]:
    """--location の候補: カレントと「マイ Tableau リポジトリ」の Workbooks にある <タイトル>.twbx / .twb。

    案内に表示するだけで、自動では使わない (同じ名前の別のファイルかもしれないため)。
    """
    stem = title
    for suffix in WORKBOOK_SUFFIXES:
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    if not stem:
        return []
    found: list[Path] = []
    for folder in folders if folders is not None else _candidate_folders():
        for suffix in WORKBOOK_SUFFIXES:
            path = folder / f"{stem}{suffix}"
            try:
                if path.is_file() and path.resolve() not in {p.resolve() for p in found}:
                    found.append(path)
            except OSError:
                continue
    return found


def temporary_location_message(
    title: str,
    t: Translator,
    what: str,
    then: str = "",
    option: str = "--location",
    folders: list[Path] | None = None,
) -> str:
    """一時コピーなので保存先が分からない、という案内 (候補があれば添える)。

    what は分からなくなるもの (例: t("notes.json の場所", "where notes.json goes"))、
    then はその代わりにどうするか (例: t("カレントフォルダから探します。", "...")。
    """
    then = f"{then} " if then and t.is_english else then
    lines = [
        t(
            f"Tableau Studio で .twbx を開いているため、{what}が分かりません "
            "(Studio は展開した一時コピーの場所しか返しません)。"
            f"{then}開いた .twbx のパスを {option} で指定してください。",
            f"The workbook is a .twbx opened in Tableau Studio, so twbdoc cannot tell "
            f"{what} (Studio reports only its temporary unpacked copy). "
            f"{then}Give the path of the .twbx you opened with {option}.",
        )
    ]
    candidates = location_candidates(title, folders)
    if candidates:
        lines.append(t("  候補 (同じ名前のファイル。開いたものか確かめてから指定してください):",
                       "  Candidates (files with the same name; check it is the one you opened):"))
        lines.extend(f"    {option} \"{path}\"" for path in candidates)
    return "\n".join(lines)
