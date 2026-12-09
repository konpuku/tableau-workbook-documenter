"""ライブ監視ループ: 取得 → 解析 → CI チェック → 差分 → 出力 → 通知。"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Union

from ..catalog import find_catalog, load_catalog
from ..ci.config import CheckConfig
from ..ci.diff import (
    diff_findings,
    diff_snapshots,
    labels_for,
    renames_from_ids,
    snapshot,
)
from ..ci.report import to_json, to_report_dict
from ..ci.rules import Finding, count_by_severity, run_checks, studio_invalid_fields
from ..errors import InvalidFileError, TwbDocError
from ..i18n import JA, Translator
from ..loader import parse_workbook_xml_bytes
from ..notes import load_notes, notes_path_for
from ..parsers import parse_workbook
from ..renderers import render
from ..renderers.html import render_html
from ..renderers.lineage import lineage_graph
from .location import is_temporary_location, saved_location, temporary_location_message
from .source import Snapshot, Source
from .studio import StudioError

MAX_EVENTS = 100

OutDir = Union[Path, Callable[[Snapshot], "Path | None"], None]


def default_out_dir(snap: Snapshot, location: Path | None = None) -> Path:
    """保存先が分かればワークブックの隣の <名前>.twbdoc/、分からなければカレントの twbdoc_live/。

    location は Studio で開いている .twbx の保存先 (--location)。指定が無く、Studio の
    location が .twbx の一時コピー (TableauTemp) なら、一時フォルダには書かない。
    """
    path = saved_location(snap.location, location if snap.source == "studio" else None)
    if path is not None:
        return path.parent / f"{path.stem}.twbdoc"
    return Path.cwd() / "twbdoc_live"


@dataclass
class LiveState:
    """ダッシュボードに配信する状態。version が変わるたびに SSE で通知する。"""

    lang: str = "ja"
    version: int = 0
    status: dict = field(default_factory=dict)
    workbook: str = ""
    updated_at: str = ""
    digest: str = ""
    error: str = ""
    findings: tuple[Finding, ...] = ()
    new_ids: tuple[str, ...] = ()
    events: list[dict] = field(default_factory=list)
    spec_markdown: str = ""
    spec_html: str = ""
    # 依存関係タブのノードとエッジ (/api/lineage。state には含めない)
    lineage: dict = field(default_factory=dict)
    out_dir: str = ""
    # 使っている台帳 ({"path", "entries", "certified"})。無ければ None
    catalog: dict | None = None
    # 利用者への案内 (Studio の .twbx で保存先が分からないときなど)。無ければ空
    notice: str = ""

    def to_dict(self) -> dict:
        return {
            "lang": self.lang,
            "version": self.version,
            "status": self.status,
            "workbook": self.workbook,
            "updated_at": self.updated_at,
            "error": self.error,
            "summary": count_by_severity(self.findings),
            "findings": [
                {**f.to_dict(), "is_new": f.id in self.new_ids} for f in self.findings
            ],
            "events": self.events,
            "out_dir": self.out_dir,
            "catalog": self.catalog,
            "notice": self.notice,
        }


def _event_finding(finding: Finding) -> dict:
    """変更履歴に載せる検出 (画面は category を短い見出しに使う)。"""
    return {
        "id": finding.id,
        "rule": finding.rule,
        "category": finding.category,
        "target": finding.target,
        "severity": finding.severity,
    }


class LiveRunner:
    def __init__(
        self,
        source: Source,
        out_dir: OutDir,
        config: CheckConfig | None = None,
        t: Translator = JA,
        interval: float = 2.0,
        catalog_path: Path | None = None,
        location: Path | None = None,
    ) -> None:
        self.source = source
        # Studio で開いている .twbx の保存先 (--location)。Studio は一時コピーの場所しか返さない
        self.location = location
        # 台帳 (twbdoc-catalog.json)。指定が無ければワークブックのフォルダから遡って探す
        self.catalog_path = catalog_path
        self.out_dir = out_dir
        self.config = config or CheckConfig()
        self.t = t
        self.interval = interval
        self.state = LiveState(lang=t("ja", "en"))
        self.changed = threading.Condition()
        self._stop = threading.Event()
        self._prev_snapshot: dict | None = None
        self._prev_findings: tuple[Finding, ...] | None = None
        self._last_out = ""
        self._prev_sheet_ids: dict[str, str] | None = None
        # 削除した項目も表示名で履歴に出すため、前回の表示名を持つ
        self._prev_labels: dict[str, str] = {}
        # notes.json だけが変わったときも設計書を作り直すため、最後の取得結果と更新時刻を持つ
        self._last_snap: Snapshot | None = None
        self._notes_mtime: float | None = None
        # 台帳だけが変わったときも検査し直すため、読んだ台帳と更新時刻を持つ
        self._catalog_key: tuple[Path, float] | None = None
        self._catalog = None

    # --- ループ ---------------------------------------------------------------

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def wait(self, seconds: float) -> None:
        self._stop.wait(seconds)

    def stop(self) -> None:
        self._stop.set()
        with self.changed:
            self.changed.notify_all()

    def run_forever(self) -> None:
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(self.interval)

    def tick(self) -> bool:
        """1 回ポーリングする。状態が更新されたら True。"""
        try:
            snap = self.source.poll()
        except (StudioError, TwbDocError, OSError) as error:
            return self._publish(status=self.source.status(), error=str(error))
        if snap is None and self._last_snap is not None and (
            self._notes_changed(self._last_snap) or self._catalog_changed(self._last_snap)
        ):
            snap = self._last_snap
        if snap is None:
            status = self.source.status()
            if status != self.state.status or self.state.error:
                return self._publish(status=status, error="")
            return False
        try:
            self.process(snap)
        except (TwbDocError, ValueError) as error:
            # 解析できない途中状態でも前回の結果は残す
            return self._publish(status=self.source.status(), error=str(error))
        return True

    # --- 処理 ---------------------------------------------------------------

    def workbook_path(self, snap: Snapshot) -> Path | None:
        """隣に notes.json などを置く基準のワークブック。分からなければ None。

        Studio では --location を優先する。.twbx の一時コピーや未保存なら None。
        """
        return saved_location(snap.location, self.location if snap.source == "studio" else None)

    def notes_path(self, snap: Snapshot) -> Path | None:
        """保存先が分かれば、その隣の <名前>.twbdoc/notes.json。"""
        path = self.workbook_path(snap)
        return notes_path_for(path) if path is not None else None

    def _notice(self, snap: Snapshot) -> str:
        """.twbx の一時コピーで保存先が分からないときの案内。"""
        if self.workbook_path(snap) is not None or not is_temporary_location(snap.location):
            return ""
        t = self.t
        return temporary_location_message(
            snap.title, t,
            t("notes.json・出力・台帳の場所", "where notes.json, the outputs and the catalog are"),
            t("説明 (notes.json) は読まず、出力と台帳はカレントフォルダを使います。",
              "Descriptions (notes.json) are not read; the outputs and the catalog use the "
              "current folder."),
            option="--location",
        )

    def _notes_mtime_of(self, snap: Snapshot) -> float | None:
        path = self.notes_path(snap)
        try:
            return path.stat().st_mtime if path is not None else None
        except OSError:
            return None

    def _notes_changed(self, snap: Snapshot) -> bool:
        return self._notes_mtime_of(snap) != self._notes_mtime

    def _load_notes(self, snap: Snapshot):
        self._notes_mtime = self._notes_mtime_of(snap)
        path = self.notes_path(snap)
        if path is None:
            return None
        try:
            return load_notes(path, self.t)
        except InvalidFileError:
            return None  # 壊れた notes.json があっても監視は止めない

    def _catalog_key_of(self, snap: Snapshot) -> tuple[Path, float] | None:
        path = self.catalog_path or find_catalog(self.workbook_path(snap) or Path.cwd())
        try:
            return (path, path.stat().st_mtime) if path is not None else None
        except OSError:
            return None

    def _catalog_changed(self, snap: Snapshot) -> bool:
        return self._catalog_key_of(snap) != self._catalog_key

    def _load_catalog(self, snap: Snapshot):
        key = self._catalog_key_of(snap)
        if key != self._catalog_key:
            self._catalog_key = key
            try:
                self._catalog = load_catalog(key[0], self.t) if key is not None else None
            except InvalidFileError:
                self._catalog = None  # 壊れた台帳があっても監視は止めない
        return self._catalog

    def process(self, snap: Snapshot) -> None:
        t = self.t
        source_file = f"{snap.title}.twb"
        root = parse_workbook_xml_bytes(snap.xml, source_file, t)
        workbook = parse_workbook(root, source_file=source_file)
        extra = studio_invalid_fields(snap.diagnostics, snap.sheet_names, t)
        catalog = self._load_catalog(snap)
        findings = run_checks(workbook, t, extra, self.config, catalog)
        current = snapshot(workbook)
        sheet_renames = renames_from_ids(self._prev_sheet_ids, snap.sheet_ids)
        labels = labels_for(workbook)
        changes = diff_snapshots(
            self._prev_snapshot,
            current,
            {**self._prev_labels, **labels},
            t,
            renames={"worksheet": sheet_renames, "dashboard": sheet_renames},
        )
        new, resolved = diff_findings(self._prev_findings, findings)
        markdown = render(
            workbook, generated_at=snap.fetched_at, samples=None, t=t,
            notes=self._load_notes(snap),
        )
        self._last_snap = snap
        html = render_html(
            markdown,
            title=f"{snap.title} " + t("設計書", "Documentation"),
            load_image=lambda _src: None,
            t=t,
            theme=self.config.theme,
        )
        at = snap.fetched_at.isoformat(timespec="seconds")
        event = {
            "at": at,
            "unsaved": snap.unsaved,
            "initial": self._prev_snapshot is None,
            "changes": [c.to_dict() for c in changes],
            "new": [_event_finding(f) for f in new],
            "resolved": [_event_finding(f) for f in resolved],
            "summary": count_by_severity(findings),
        }
        report = to_report_dict(snap.title, findings, snap.fetched_at, snap.source)
        self._write_outputs(snap, markdown, html, report, event)
        self._prev_snapshot = current
        self._prev_findings = findings
        self._prev_sheet_ids = snap.sheet_ids
        self._prev_labels = labels
        lineage = lineage_graph(workbook, findings)
        with self.changed:
            state = self.state
            state.workbook = snap.title
            state.updated_at = at
            state.digest = snap.digest
            state.findings = findings
            state.new_ids = tuple(f.id for f in new)
            if event["initial"] or changes or new or resolved:
                state.events = [event, *state.events][:MAX_EVENTS]
            state.spec_markdown = markdown
            state.spec_html = html
            state.lineage = lineage
            state.status = self.source.status()
            state.error = ""
            state.out_dir = self._last_out
            state.notice = self._notice(snap)
            state.catalog = None if catalog is None else {
                "path": str(catalog.path) if catalog.path else "",
                "entries": len(catalog.entries),
                "certified": sum(e.status == "certified" for e in catalog.entries),
            }
            state.version += 1
            self.changed.notify_all()

    def _publish(self, status: dict, error: str) -> bool:
        with self.changed:
            if status == self.state.status and error == self.state.error:
                return False
            self.state.status = status
            self.state.error = error
            self.state.version += 1
            self.changed.notify_all()
        return True

    def _write_outputs(
        self, snap: Snapshot, markdown: str, html: str, report: dict, event: dict
    ) -> None:
        if self.out_dir is default_out_dir:
            out = default_out_dir(snap, self.location)
        else:
            out = self.out_dir(snap) if callable(self.out_dir) else self.out_dir
        if out is None:
            return
        self._last_out = str(out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "spec.md").write_text(markdown, encoding="utf-8")
        (out / "spec.html").write_text(html, encoding="utf-8")
        (out / "findings.json").write_text(to_json(report) + "\n", encoding="utf-8")
        with (out / "history.jsonl").open("a", encoding="utf-8") as history:
            history.write(json.dumps(event, ensure_ascii=False) + "\n")

    def wait_for_change(self, version: int, timeout: float) -> int:
        """state.version が version から変わるまで待ち、現在の version を返す。"""
        deadline = time.monotonic() + timeout
        with self.changed:
            while self.state.version == version and not self._stop.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.changed.wait(remaining)
            return self.state.version

    def last_snapshot(self) -> Snapshot | None:
        """最後に解析したワークブック (編集の候補を作るため)。"""
        return self._last_snap

    def current_catalog(self):
        """最後に読んだ台帳 (無ければ None)。"""
        return self._catalog

    def snapshot_state(self) -> dict:
        with self.changed:
            return self.state.to_dict()

    def spec(self, kind: str) -> str:
        with self.changed:
            return self.state.spec_html if kind == "html" else self.state.spec_markdown

    def lineage(self) -> dict:
        """依存関係タブ用のノードとエッジ (まだ解析していなければ空)。"""
        with self.changed:
            return {"version": self.state.version, **(self.state.lineage or {"nodes": [], "edges": []})}

    def report(self) -> dict:
        with self.changed:
            return to_report_dict(
                self.state.workbook or "",
                self.state.findings,
                datetime.now(),
                self.state.status.get("source", ""),
            )
