"""公開前レビューの材料 (`twbdoc review`)。

基準 (保存済みのファイルなど) と今のワークブックの構造差分、指摘の新規・解消・残り、
Live CI の変更履歴 (history.jsonl) をまとめる。Tableau Agent の twbdoc-review スキルが、
これをもとに変更の要約・残っている問題・公開時のメモを文章にする。
twbdoc 自身は文章を書かない (生成 AI を使わない)。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..i18n import JA, Translator
from ..model import Workbook
from .diff import diff_findings, diff_snapshots, labels_for, snapshot
from .rules import Finding, count_by_severity

SCHEMA_VERSION = 1
MAX_HISTORY = 50


def review_report(
    current: Workbook,
    current_findings: tuple[Finding, ...],
    base: Workbook | None = None,
    base_findings: tuple[Finding, ...] | None = None,
    history: list[dict] | None = None,
    t: Translator = JA,
) -> dict:
    """レビュー用の dict。base が無ければ差分は空 (history と残りの指摘だけ)。"""
    changes: tuple = ()
    if base is not None:
        # 削除された要素も表示名で示すため、基準側の表示名も使う
        labels = {**labels_for(base), **labels_for(current)}
        changes = diff_snapshots(snapshot(base), snapshot(current), labels, t)
    new, resolved = diff_findings(base_findings if base is not None else None, current_findings)
    return {
        "schema_version": SCHEMA_VERSION,
        "workbook": current.meta.source_file,
        "base": None if base is None else base.meta.source_file,
        "changes": [c.to_dict() for c in changes],
        "findings": {
            "summary": count_by_severity(current_findings),
            "base_summary": None if base_findings is None else count_by_severity(base_findings),
            "new": [f.to_dict() for f in new],
            "resolved": [f.to_dict() for f in resolved],
            "remaining": [f.to_dict() for f in current_findings],
        },
        "history": history or [],
    }


def read_history(path: Path, limit: int = MAX_HISTORY) -> list[dict]:
    """Live CI の history.jsonl の新しい方から limit 件 (古い順)。読めなければ空。"""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    events: list[dict] = []
    for line in lines[-limit:]:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events
