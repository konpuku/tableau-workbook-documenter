"""Live CI の編集: プレビュー → 人の確認 → 検査 → 適用 → 元に戻す。

XML の書き換えは twbdoc/edits.py、Tableau への書き込みは External Client API
(live/studio.py) が行う。ここでは次の約束を守る。

- 書き込むのは Tableau Studio に接続しているときだけ (保存済みファイルの監視では編集しない)
- プレビューのときの XML と、適用の直前に取り直した XML が違えば止める
- 適用の前に document:validate で検査し、エラーがあれば書き込まない
- 元に戻すのは、適用のあとにワークブックが変わっていないときだけ
"""

from __future__ import annotations

import hashlib
import secrets
import threading
from dataclasses import dataclass

from .. import edits
from ..edits import EditError
from ..errors import InvalidFileError
from ..i18n import Translator
from ..notes import is_stale, load_notes
from .studio import StudioError


@dataclass(frozen=True)
class _Pending:
    id: str
    base_digest: str
    result: edits.EditResult


@dataclass(frozen=True)
class _Applied:
    base_digest: str
    after_digest: str
    summary: dict


def _digest(xml: bytes) -> str:
    return hashlib.sha256(xml).hexdigest()


class LiveEditor:
    def __init__(self, runner) -> None:
        self.runner = runner
        self._lock = threading.Lock()
        self._pending: _Pending | None = None
        self._applied: _Applied | None = None

    @property
    def t(self) -> Translator:
        return self.runner.t

    # --- 状態 ---------------------------------------------------------------

    def _client(self):
        source = self.runner.source
        if not hasattr(source, "client"):
            raise EditError(self.t(
                "編集は Tableau Studio に接続しているときだけ使えます (保存済みファイルの監視では編集しません)。",
                "Editing is available only while connected to Tableau Studio "
                "(not while watching a saved file).",
            ))
        if not source.status().get("connected"):
            raise EditError(self.t("Tableau Studio に接続していません。", "Not connected to Tableau Studio."))
        return source.client()

    def candidates(self) -> dict:
        """編集の候補 (計算フィールドと重複のまとまり) と、元に戻せるか。"""
        t = self.t
        try:
            self._client()
            enabled, reason = True, ""
        except (EditError, StudioError) as error:
            enabled, reason = False, str(error)
        snap = self.runner.last_snapshot()
        calcs, groups = [], []
        if snap is not None:
            try:
                root, _ = edits.parse(snap.xml)
            except EditError:
                root = None
            if root is not None:
                notes = self._notes(snap)
                for calc in edits.list_calcs(root):
                    item = calc.to_dict()
                    note = notes.calculated_fields.get(calc.name) if notes else None
                    if note is not None and note.description:
                        item["note"] = {
                            "description": note.description,
                            "source": note.source,
                            "stale": is_stale(note, calc.formula),
                        }
                    calcs.append(item)
                groups = [
                    g.to_dict() for g in edits.duplicate_groups(root, self.runner.current_catalog(), t)
                ]
        with self._lock:
            applied = self._applied
        return {
            "enabled": enabled,
            "reason": reason,
            "calcs": calcs,
            "duplicates": groups,
            "undo": applied.summary if applied else None,
        }

    def _notes(self, snap):
        path = self.runner.notes_path(snap)
        if path is None:
            return None
        try:
            return load_notes(path, self.t)
        except InvalidFileError:
            return None

    # --- 操作 ---------------------------------------------------------------

    def preview(self, request: dict) -> dict:
        t = self.t
        client = self._client()
        xml = client.document()
        kind = request.get("kind")
        datasource = str(request.get("datasource") or "")
        if kind == "comment":
            result = edits.set_comment(
                xml, datasource, str(request.get("name") or ""), str(request.get("comment") or ""), t
            )
        elif kind == "merge":
            result = edits.merge(
                xml, datasource, str(request.get("keep") or ""), str(request.get("drop") or ""),
                self.runner.current_catalog(), t,
            )
        else:
            raise EditError(t("編集の種類が不明です。", "Unknown kind of edit."))
        pending = _Pending(id=secrets.token_hex(8), base_digest=_digest(xml), result=result)
        with self._lock:
            self._pending = pending
        return {"id": pending.id, "summary": result.summary}

    def cancel(self) -> dict:
        with self._lock:
            self._pending = None
        return {"ok": True}

    def apply(self, preview_id: str) -> dict:
        t = self.t
        with self._lock:
            pending = self._pending
            if pending is None or pending.id != preview_id:
                raise EditError(t(
                    "プレビューが見つかりません。もう一度プレビューしてください。",
                    "The preview was not found. Preview the edit again.",
                ))
            self._pending = None
        client = self._client()
        if _digest(client.document()) != pending.base_digest:
            raise EditError(t(
                "プレビューのあとにワークブックが変わりました。もう一度プレビューしてください。",
                "The workbook changed after the preview. Preview the edit again.",
            ))
        validation = client.validate_document(pending.result.xml)
        if validation.get("isValid") is False:
            problems = [
                str(issue.get("message", ""))
                for issue in validation.get("issues", [])
                if issue.get("severity", "error") == "error"
            ]
            raise EditError(t("Tableau の検査で問題が見つかったため、適用しませんでした: ",
                              "Tableau's validation found problems, so nothing was applied: ")
                            + "; ".join(problems[:3]))
        client.apply_document(pending.result.xml)
        after = _digest(client.document())
        with self._lock:
            self._applied = _Applied(
                base_digest=pending.base_digest, after_digest=after, summary=pending.result.summary
            )
        self._refresh()
        return {"ok": True, "summary": pending.result.summary}

    def undo(self) -> dict:
        t = self.t
        with self._lock:
            applied = self._applied
        if applied is None:
            raise EditError(t("元に戻せる編集がありません。", "There is no edit to undo."))
        client = self._client()
        if _digest(client.document()) != applied.after_digest:
            with self._lock:
                self._applied = None
            raise EditError(t(
                "適用のあとにワークブックが変わったため、Live CI からは元に戻せません。"
                "Tableau の [編集] > [元に戻す] を使ってください。",
                "The workbook changed after the edit, so Live CI cannot undo it. "
                "Use Edit > Undo in Tableau.",
            ))
        client.undo()
        restored = _digest(client.document()) == applied.base_digest
        with self._lock:
            self._applied = None
        self._refresh()
        return {"ok": True, "restored": restored}

    def _refresh(self) -> None:
        invalidate = getattr(self.runner.source, "invalidate", None)
        if invalidate is not None:
            invalidate()
