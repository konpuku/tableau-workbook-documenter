"""Tableau Studio で開いた .twbx の保存先 (--location) のテスト (#84)。

Studio は .twbx を開くと、GET /v0/workbook の location に展開した一時コピー
(...\\Temp\\TableauTemp\\<数字>\\<名前>.twb) を返す。notes.json・履歴・設定・台帳を
一時フォルダで扱わず、--location で受け取った .twbx の隣を使うことを確かめる。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from twbdoc.cli import main
from twbdoc.commands import EXIT_INPUT_ERROR, EXIT_OK
from twbdoc.i18n import EN, JA
from twbdoc.live.location import (
    is_temporary_location,
    location_candidates,
    saved_location,
    temporary_location_message,
)
from twbdoc.live.runner import LiveRunner, default_out_dir
from twbdoc.live.source import Snapshot
from twbdoc.notes import load_notes, notes_path_for

WINDOWS_TEMP = r"C:\Users\someone\AppData\Local\Temp\TableauTemp\0123456789\Superstore.twb"


class TestIsTemporaryLocation:
    @pytest.mark.parametrize("location", [
        WINDOWS_TEMP,
        "C:/Users/someone/AppData/Local/Temp/TableauTemp/42/Book.twb",
        r"C:\Temp\tableautemp\1\Book.twb",
        r"D:\x\TableauTemp\9\nested\Book.twb",
    ])
    def test_一時コピー(self, location) -> None:
        assert is_temporary_location(location)

    @pytest.mark.parametrize("location", [
        None,
        "",
        r"C:\Users\someone\Documents\Superstore.twbx",
        r"C:\Users\someone\Documents\TableauTemp.twbx",
        "/home/someone/Book.twb",
    ])
    def test_一時コピーではない(self, location) -> None:
        assert not is_temporary_location(location)

    def test_Path_も受け取る(self, tmp_path) -> None:
        assert is_temporary_location(tmp_path / "TableauTemp" / "1" / "Book.twb")


class TestSavedLocation:
    def test_指定があればそれを使う(self, tmp_path) -> None:
        override = tmp_path / "Superstore.twbx"
        assert saved_location(WINDOWS_TEMP, override) == override

    def test_一時コピーと未保存は分からない(self) -> None:
        assert saved_location(WINDOWS_TEMP) is None
        assert saved_location(None) is None

    def test_保存済みならそのまま(self, tmp_path) -> None:
        assert saved_location(str(tmp_path / "Book.twb")) == tmp_path / "Book.twb"


class TestCandidates:
    def test_同じ名前の_twbx_と_twb_を候補にする(self, tmp_path) -> None:
        (tmp_path / "a").mkdir()
        (tmp_path / "a" / "Superstore.twbx").write_bytes(b"")
        (tmp_path / "b").mkdir()
        (tmp_path / "b" / "Superstore.twb").write_bytes(b"")
        (tmp_path / "b" / "Other.twbx").write_bytes(b"")
        found = location_candidates("Superstore", [tmp_path / "a", tmp_path / "b", tmp_path / "none"])
        assert found == [tmp_path / "a" / "Superstore.twbx", tmp_path / "b" / "Superstore.twb"]

    def test_タイトルの拡張子は取り除く(self, tmp_path) -> None:
        (tmp_path / "Superstore.twbx").write_bytes(b"")
        assert location_candidates("Superstore.twbx", [tmp_path]) == [tmp_path / "Superstore.twbx"]

    def test_同じフォルダを二度数えない(self, tmp_path) -> None:
        (tmp_path / "Superstore.twbx").write_bytes(b"")
        assert len(location_candidates("Superstore", [tmp_path, tmp_path])) == 1

    @pytest.mark.parametrize("t", [JA, EN])
    def test_案内に候補を添える(self, tmp_path, t) -> None:
        (tmp_path / "Superstore.twbx").write_bytes(b"")
        message = temporary_location_message("Superstore", t, "x", folders=[tmp_path])
        assert "--location" in message and ".twbx" in message
        assert str(tmp_path / "Superstore.twbx") in message

    def test_候補が無ければ案内だけ(self, tmp_path) -> None:
        message = temporary_location_message("Superstore", EN, "where notes.json goes", folders=[tmp_path])
        assert "Candidates" not in message
        assert "where notes.json goes" in message


# --- コマンド ------------------------------------------------------------------


@pytest.fixture()
def temp_copy(tmp_path: Path, minimal_twb_xml: str) -> Path:
    """Studio が .twbx を展開した一時コピー (TableauTemp\\<数字>\\Book.twb)。"""
    path = tmp_path / "Temp" / "TableauTemp" / "1234" / "Book.twb"
    path.parent.mkdir(parents=True)
    path.write_text(minimal_twb_xml, encoding="utf-8")
    return path


@pytest.fixture()
def opened(tmp_path: Path, minimal_twb_xml: str) -> Path:
    """利用者が開いた保存済みのワークブック (テストでは中身の読める .twb で代用)。"""
    path = tmp_path / "work" / "Book.twb"
    path.parent.mkdir(parents=True)
    path.write_text(minimal_twb_xml, encoding="utf-8")
    return path


@pytest.fixture()
def fake_studio(monkeypatch, temp_copy: Path, minimal_twb_xml: str, tmp_path: Path):
    """location に一時コピーを返す Studio。カレントは何も無いフォルダにする。"""
    from twbdoc.live import studio

    class FakeClient:
        def workbook(self) -> dict:
            return {"title": "Book", "location": str(temp_copy), "unsavedChanges": False,
                    "worksheets": []}

        def document(self) -> bytes:
            return minimal_twb_xml.encode("utf-8")

        def diagnostics(self) -> dict:
            return {}

    monkeypatch.setattr(studio, "connect", lambda workbook=None: FakeClient())
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    return FakeClient


def _draft(tmp_path: Path, capsys) -> Path:
    assert main(["notes", "status", "--studio", "--notes", str(tmp_path / "probe.json")]) == EXIT_OK
    name = json.loads(capsys.readouterr().out)["calculated_fields"][0]["name"]
    draft = tmp_path / "notes.draft.json"
    draft.write_text(json.dumps({"calculated_fields": {name: {"description": "説明"}}}), encoding="utf-8")
    return draft


class TestNotes:
    def test_一時コピーなら保存せずに保存先を聞く(self, fake_studio, temp_copy, tmp_path, capsys) -> None:
        draft = _draft(tmp_path, capsys)
        assert main(["notes", "apply", "--studio", "--draft", str(draft), "--lang", "en"]) == EXIT_INPUT_ERROR
        err = capsys.readouterr().err
        assert "--location" in err and "--notes" in err and ".twbx" in err
        assert not notes_path_for(temp_copy).exists()
        assert not any(temp_copy.parent.glob("*.twbdoc"))

    def test_status_も一時コピーなら入力エラー(self, fake_studio, capsys) -> None:
        assert main(["notes", "status", "--studio"]) == EXIT_INPUT_ERROR
        assert "--location" in capsys.readouterr().err

    def test_location_の隣に保存する(self, fake_studio, opened, temp_copy, tmp_path, capsys) -> None:
        draft = _draft(tmp_path, capsys)
        args = ["notes", "apply", "--studio", "--location", str(opened), "--draft", str(draft)]
        assert main(args) == EXIT_OK
        result = json.loads(capsys.readouterr().out)
        assert result["notes_file"] == str(notes_path_for(opened))
        assert load_notes(notes_path_for(opened)) is not None
        assert not notes_path_for(temp_copy).exists()

        assert main(["notes", "status", "--studio", "--location", str(opened)]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["exists"] is True

    def test_notes_を直接指定してもよい(self, fake_studio, tmp_path, capsys) -> None:
        target = tmp_path / "mine" / "notes.json"
        assert main(["notes", "status", "--studio", "--notes", str(target)]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["notes_file"] == str(target)


class TestReview:
    def _history(self, workbook: Path) -> None:
        folder = workbook.parent / f"{workbook.stem}.twbdoc"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "history.jsonl").write_text(
            json.dumps({"at": "2026-12-01T10:00:00", "changes": [], "new": [], "resolved": []}) + "\n",
            encoding="utf-8",
        )

    def test_一時コピーの履歴と基準は使わない(self, fake_studio, temp_copy, capsys) -> None:
        self._history(temp_copy)
        assert main(["review", "--studio"]) == EXIT_OK
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["base_file"] is None
        assert data["history"] == []
        assert "--location" in captured.err

    def test_location_の履歴と保存済みファイルを使う(self, fake_studio, opened, capsys) -> None:
        self._history(opened)
        assert main(["review", "--studio", "--location", str(opened)]) == EXIT_OK
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["base_file"] == str(opened)
        assert data["history"][0]["at"] == "2026-12-01T10:00:00"
        assert "--location" not in captured.err

    def test_fix_plan_も設定を一時フォルダから探さない(self, fake_studio, temp_copy, capsys) -> None:
        (temp_copy.parent / ".twbdoc.json").write_text("{", encoding="utf-8")  # 読めば入力エラー
        assert main(["fix-plan", "--studio"]) == EXIT_OK
        assert "--location" in capsys.readouterr().err


class TestCatalog:
    def test_一時コピーなら台帳を作らずに保存先を聞く(self, fake_studio, temp_copy, tmp_path, capsys) -> None:
        draft = tmp_path / "draft.json"
        draft.write_text('{"entries": [{"id": "a", "name": "A"}]}', encoding="utf-8")
        assert main(["catalog", "apply", "--studio", "--draft", str(draft)]) == EXIT_INPUT_ERROR
        assert "--location" in capsys.readouterr().err
        assert not list(temp_copy.parent.glob("*.json"))

    def test_location_のフォルダに台帳を作り_そこから探す(self, fake_studio, opened, tmp_path, capsys) -> None:
        draft = tmp_path / "draft.json"
        draft.write_text('{"entries": [{"id": "a", "name": "粗利"}]}', encoding="utf-8")
        args = ["catalog", "apply", "--studio", "--location", str(opened), "--draft", str(draft)]
        assert main(args) == EXIT_OK
        catalog = Path(json.loads(capsys.readouterr().out)["catalog"])
        assert catalog.parent == opened.parent
        assert main(["catalog", "find", "粗利", "--studio", "--location", str(opened)]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["catalog"] == str(catalog)
        # --location が無ければ一時フォルダ (とその上) ではなくカレントから探す
        assert main(["catalog", "find", "粗利", "--studio"]) == EXIT_INPUT_ERROR


class TestReports:
    def test_export_は一時コピーかどうかを返す(self, fake_studio, capsys) -> None:
        assert main(["export", "--studio"]) == EXIT_OK
        workbook = json.loads(capsys.readouterr().out)["workbook"]
        assert workbook["temporary_copy"] is True

    def test_studio_status_も一時コピーかどうかを返す(self, fake_studio, capsys) -> None:
        assert main(["studio-status"]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["temporary_copy"] is True


# --- Live CI -------------------------------------------------------------------


class OneShotSource:
    name = "studio"

    def __init__(self, snap: Snapshot) -> None:
        self.snap = snap
        self.sent = False

    def poll(self) -> Snapshot | None:
        if self.sent:
            return None
        self.sent = True
        return self.snap

    def status(self) -> dict:
        return {"source": "studio", "connected": True, "location": self.snap.location, "error": ""}


class TestLive:
    def _snap(self, temp_copy: Path, minimal_twb_xml: str) -> Snapshot:
        return Snapshot(xml=minimal_twb_xml.encode("utf-8"), title="Book", source="studio",
                        location=str(temp_copy))

    def test_既定の出力先は一時フォルダにしない(self, temp_copy, opened, minimal_twb_xml, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        snap = self._snap(temp_copy, minimal_twb_xml)
        assert default_out_dir(snap) == tmp_path / "twbdoc_live"
        assert default_out_dir(snap, opened) == opened.parent / "Book.twbdoc"
        file_snap = Snapshot(xml=b"", title="Book", source="file", location=str(opened))
        assert default_out_dir(file_snap, tmp_path / "x.twbx") == opened.parent / "Book.twbdoc"

    def test_一時コピーなら案内を出し_notes_を読まない(
        self, temp_copy, minimal_twb_xml, tmp_path, monkeypatch
    ) -> None:
        cwd = tmp_path / "cwd"
        cwd.mkdir()
        monkeypatch.chdir(cwd)
        runner = LiveRunner(OneShotSource(self._snap(temp_copy, minimal_twb_xml)), default_out_dir)
        runner.tick()
        state = runner.snapshot_state()
        assert "--location" in state["notice"]
        assert runner.notes_path(runner.last_snapshot()) is None
        assert Path(state["out_dir"]) == cwd / "twbdoc_live"
        assert not any(temp_copy.parent.glob("*.twbdoc"))

    def test_location_の隣の_notes_を読み_隣に出力する(
        self, temp_copy, opened, minimal_twb_xml, tmp_path, monkeypatch, capsys
    ) -> None:
        monkeypatch.chdir(tmp_path)
        from twbdoc.notes import Notes, WorkbookNote, save_notes

        save_notes(notes_path_for(opened), Notes(workbook=WorkbookNote("売上を見るためのブック")))
        runner = LiveRunner(
            OneShotSource(self._snap(temp_copy, minimal_twb_xml)), default_out_dir, location=opened,
        )
        runner.tick()
        state = runner.snapshot_state()
        assert state["notice"] == ""
        assert runner.notes_path(runner.last_snapshot()) == notes_path_for(opened)
        assert "売上を見るためのブック" in runner.spec("markdown")
        assert Path(state["out_dir"]) == opened.parent / "Book.twbdoc"
        assert (opened.parent / "Book.twbdoc" / "history.jsonl").is_file()

    def test_watch_の_location_はファイル監視と併用できない(self, opened, capsys) -> None:
        assert main(["watch", str(opened), "--location", str(opened)]) == EXIT_INPUT_ERROR
