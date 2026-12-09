"""Live CI の編集 (live/editor.py とサーバーの書き込み要求) のテスト (#66)。

External Client API の書き込み (検査・適用・元に戻す) を偽サーバーで再現する。
"""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from twbdoc.edits import EditError
from twbdoc.live.editor import LiveEditor
from twbdoc.live.runner import LiveRunner
from twbdoc.live.server import TOKEN_HEADER, LiveServer, dashboard_html
from twbdoc.live.source import FileSource, StudioSource
from twbdoc.live.studio import StudioClient, StudioInstance

from test_edits import DS, WORKBOOK

TOKEN = "studio-token"


class WritableStudio:
    """読み取りに加えて、検査・適用・元に戻すを持つ External Client API の偽物。"""

    def __init__(self, xml: str) -> None:
        self.xml = xml
        self.history: list[str] = []
        self.invalid = False
        self.applied: list[str] = []
        studio = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def _auth(self) -> bool:
                return self.headers.get("Authorization") == f"Bearer {TOKEN}"

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/v0/health":
                    return self._json({"status": "OK"})
                if not self._auth():
                    return self._json({"code": "unauthorized"}, 401)
                if self.path == "/v0/workbook":
                    return self._json({"title": "Book", "location": None, "unsavedChanges": True,
                                       "worksheets": [], "dashboards": [], "storyboards": []})
                if self.path == "/v0/workbook/document":
                    body = studio.xml.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == "/v0/workbook/diagnostics":
                    return self._json({"worksheets": []})
                return self._json({"code": "not-found"}, 404)

            def do_POST(self) -> None:  # noqa: N802
                if not self._auth():
                    return self._json({"code": "unauthorized"}, 401)
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
                if self.path == "/v0/workbook/document:validate":
                    if studio.invalid:
                        return self._json({"isValid": False, "issues": [
                            {"severity": "error", "message": "column defined more than once"}]})
                    return self._json({"isValid": True, "issues": []})
                if self.path == "/v0/workbook/document":
                    studio.history.append(studio.xml)
                    studio.xml = body
                    studio.applied.append(body)
                    return self._json({"id": "op", "state": "SUCCEEDED"})
                if self.path == "/v0/workbook:undo":
                    if studio.history:
                        studio.xml = studio.history.pop()
                    return self._json({"id": "op", "state": "SUCCEEDED"})
                return self._json({"code": "not-found"}, 404)

            def _json(self, data: dict, status: int = 200) -> None:
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def client(self) -> StudioClient:
        port = self.httpd.server_address[1]
        return StudioClient(StudioInstance(base_url=f"http://127.0.0.1:{port}", token=TOKEN, pid=1))

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def studio():
    fake = WritableStudio(WORKBOOK)
    yield fake
    fake.close()


def _editor(studio: WritableStudio) -> LiveEditor:
    runner = LiveRunner(StudioSource(client=studio.client(), doc_interval=0), None)
    runner.tick()
    return LiveEditor(runner)


class TestEditor:
    def test_候補に計算フィールドと重複のまとまりが出る(self, studio: WritableStudio) -> None:
        data = _editor(studio).candidates()
        assert data["enabled"] is True
        assert {c["name"] for c in data["calcs"]} == {"[Calculation_1]", "[Calculation_2]", "[Calculation_3]"}
        assert data["duplicates"][0]["suggested_keep"] == "[Calculation_2]"
        assert data["undo"] is None

    def test_プレビューだけでは書き込まない(self, studio: WritableStudio) -> None:
        editor = _editor(studio)
        preview = editor.preview({"kind": "comment", "datasource": DS, "name": "[Calculation_1]", "comment": "説明"})
        assert preview["summary"]["after"].startswith("// 説明")
        assert studio.applied == []

    def test_適用して元に戻す(self, studio: WritableStudio) -> None:
        editor = _editor(studio)
        preview = editor.preview({"kind": "merge", "datasource": DS,
                                  "keep": "[Calculation_1]", "drop": "[Calculation_2]"})
        editor.apply(preview["id"])
        assert "Calculation_2" not in studio.xml
        assert editor.candidates()["undo"]["drop"] == "利益率 (コピー)"
        assert editor.undo() == {"ok": True, "restored": True}
        assert studio.xml == WORKBOOK
        assert editor.candidates()["undo"] is None

    def test_プレビューのあとにワークブックが変われば止める(self, studio: WritableStudio) -> None:
        editor = _editor(studio)
        preview = editor.preview({"kind": "comment", "datasource": DS, "name": "[Calculation_1]", "comment": "説明"})
        studio.xml = studio.xml.replace("判定", "判定2")
        with pytest.raises(EditError):
            editor.apply(preview["id"])
        assert studio.applied == []

    def test_Tableau_の検査で問題があれば書き込まない(self, studio: WritableStudio) -> None:
        editor = _editor(studio)
        studio.invalid = True
        preview = editor.preview({"kind": "comment", "datasource": DS, "name": "[Calculation_1]", "comment": "説明"})
        with pytest.raises(EditError, match="column defined more than once"):
            editor.apply(preview["id"])
        assert studio.applied == []

    def test_適用のあとに変わっていれば元に戻さない(self, studio: WritableStudio) -> None:
        editor = _editor(studio)
        preview = editor.preview({"kind": "comment", "datasource": DS, "name": "[Calculation_1]", "comment": "説明"})
        editor.apply(preview["id"])
        studio.xml = studio.xml.replace("判定", "判定2")
        with pytest.raises(EditError):
            editor.undo()
        assert "判定2" in studio.xml

    def test_プレビューは_1_回だけ使える(self, studio: WritableStudio) -> None:
        editor = _editor(studio)
        preview = editor.preview({"kind": "comment", "datasource": DS, "name": "[Calculation_1]", "comment": "説明"})
        editor.apply(preview["id"])
        with pytest.raises(EditError):
            editor.apply(preview["id"])

    def test_保存済みファイルの監視では編集しない(self, tmp_path) -> None:
        path = tmp_path / "Book.twb"
        path.write_text(WORKBOOK, encoding="utf-8")
        runner = LiveRunner(FileSource(path), None)
        runner.tick()
        editor = LiveEditor(runner)
        data = editor.candidates()
        assert data["enabled"] is False and data["reason"]
        assert data["calcs"]  # 候補は見せる
        with pytest.raises(EditError):
            editor.preview({"kind": "comment", "datasource": DS, "name": "[Calculation_1]", "comment": "x"})


TEXT_WORKBOOK = (
    "<?xml version='1.0' encoding='utf-8' ?><workbook>"
    "<worksheets><worksheet name='Sales'><table /></worksheet></worksheets>"
    "<dashboards><dashboard name='Overview'><zones>"
    "<zone id='1' type-v2='layout-basic' x='0' y='0' w='100000' h='100000'>"
    "<zone id='2' type-v2='layout-flow' param='vert' x='0' y='0' w='100000' h='100000'>"
    "<zone id='3' type-v2='title' x='0' y='0' w='100000' h='5000' />"
    "<zone id='4' name='Sales' x='0' y='5000' w='100000' h='95000' />"
    "</zone></zone></zones></dashboard></dashboards>"
    "<windows><window class='worksheet' name='Sales'><cards /></window></windows>"
    "</workbook>"
)


class TestTextEdits:
    """キャプションとダッシュボードの説明 (#82)。"""

    @pytest.fixture
    def text_studio(self):
        fake = WritableStudio(TEXT_WORKBOOK)
        yield fake
        fake.close()

    def test_候補にシートとダッシュボードが出る(self, text_studio: WritableStudio) -> None:
        data = _editor(text_studio).candidates()
        assert data["sheets"] == [{"name": "Sales", "caption": "", "shown": False, "dashboards": ["Overview"]}]
        assert data["dashboards"] == [{"name": "Overview", "description": ""}]

    def test_notes_の文章を添える(self) -> None:
        import xml.etree.ElementTree as ET

        from twbdoc.live.editor import _texts
        from twbdoc.notes import DashboardNote, Notes, WorksheetNote

        notes = Notes(
            dashboards={"Overview": DashboardNote(description="使い方", source="human")},
            worksheets={"Sales": WorksheetNote("月ごとの売上")},
        )
        sheets, dashboards = _texts(ET.fromstring(TEXT_WORKBOOK.split("?>", 1)[1]), "Book", notes)
        assert sheets[0]["note"] == {"text": "月ごとの売上", "source": "ai"}
        assert dashboards[0]["note"] == {"text": "使い方", "source": "human"}

    def test_キャプションと説明を適用して元に戻す(self, text_studio: WritableStudio) -> None:
        editor = _editor(text_studio)
        preview = editor.preview({"kind": "caption", "sheet": "Sales", "text": "Monthly sales"})
        assert preview["summary"]["shown_after"] is True
        editor.apply(preview["id"])
        editor.runner.tick()  # 監視が次に取り直したワークブックで候補を出す
        data = editor.candidates()
        assert data["sheets"][0]["caption"] == "Monthly sales"
        assert data["sheets"][0]["shown"] is True

        preview = editor.preview({"kind": "dashboard_text", "dashboard": "Overview", "text": "How to use"})
        assert preview["summary"]["inserted"] is True
        editor.apply(preview["id"])
        editor.runner.tick()
        assert editor.candidates()["dashboards"][0]["description"] == "How to use"
        assert editor.candidates()["undo"]["kind"] == "dashboard_text"

        assert editor.undo()["restored"] is True
        editor.runner.tick()
        assert editor.candidates()["dashboards"][0]["description"] == ""

    def test_空の文章は受け付けない(self, text_studio: WritableStudio) -> None:
        with pytest.raises(EditError):
            _editor(text_studio).preview({"kind": "caption", "sheet": "Sales", "text": "  "})


class TestServerWrites:
    @pytest.fixture
    def server(self, studio: WritableStudio):
        runner = LiveRunner(StudioSource(client=studio.client(), doc_interval=0), None)
        runner.tick()
        server = LiveServer(runner, port=0)
        server.start()
        yield server
        server.stop()

    @staticmethod
    def _opener():
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _token(self, server: LiveServer) -> str:
        with self._opener().open(server.url, timeout=5) as response:
            html = response.read().decode("utf-8")
        match = re.search(r'name="twbdoc-token" content="([^"]+)"', html)
        assert match and match.group(1) != "__TWBDOC_TOKEN__"
        return match.group(1)

    def _post(self, server: LiveServer, path: str, body: dict, headers: dict) -> tuple[int, dict]:
        request = urllib.request.Request(
            server.url + path.lstrip("/"), data=json.dumps(body).encode("utf-8"), method="POST", headers=headers
        )
        try:
            with self._opener().open(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def test_トークン_JSON_同じオリジンのときだけ受け付ける(self, server: LiveServer, studio: WritableStudio) -> None:
        token = self._token(server)
        body = {"kind": "comment", "datasource": DS, "name": "[Calculation_1]", "comment": "説明"}
        good = {"Content-Type": "application/json", TOKEN_HEADER: token}
        assert self._post(server, "/api/edit/preview", body, {"Content-Type": "application/json"})[0] == 403
        assert self._post(server, "/api/edit/preview", body, {**good, TOKEN_HEADER: "x"})[0] == 403
        assert self._post(server, "/api/edit/preview", body, {**good, "Content-Type": "text/plain"})[0] == 403
        assert self._post(server, "/api/edit/preview", body, {**good, "Origin": "http://evil.example.com"})[0] == 403
        status, preview = self._post(server, "/api/edit/preview", body, good)
        assert status == 200 and preview["summary"]["kind"] == "comment"
        status, result = self._post(server, "/api/edit/apply", {"id": preview["id"]}, good)
        assert status == 200 and result["ok"] is True
        assert "// 説明" in studio.xml

    def test_編集できないときは理由を返す(self, server: LiveServer) -> None:
        token = self._token(server)
        headers = {"Content-Type": "application/json", TOKEN_HEADER: token}
        status, data = self._post(server, "/api/edit/apply", {"id": "nope"}, headers)
        assert status == 409 and data["ok"] is False and data["error"]

    def test_候補を_GET_で返す(self, server: LiveServer) -> None:
        with self._opener().open(server.url + "api/edit", timeout=5) as response:
            data = json.loads(response.read())
        assert data["enabled"] is True and data["duplicates"]


def test_トークンの差し込み() -> None:
    html = dashboard_html("abc")
    assert b'content="abc"' in html
    # 目印は 1 か所だけ置き換える。画面の判定 (STALE_TOKEN) に目印をそのまま書くと、
    # そちらが置き換わらずに残るか、判定が常に成り立つようになる
    assert b"__TWBDOC_TOKEN__" not in html


def test_更新前のサーバーでは起動し直すよう案内する() -> None:
    """更新前のサーバーが新しい画面を配ると /api/edit が 404 になり、トークンも差し込まれない (#70)。

    そのとき編集タブが「ワークブックを待っています」のまま止まらず、起動し直すよう案内する。
    """
    html = dashboard_html("abc").decode("utf-8")
    assert html.count("staleServer:") == 2  # 日本語と英語
    assert html.count("editLoadFail:") == 2
    assert "r.status === 404" in html and "L.staleServer" in html
    # 差し込まれていない画面 (更新前のサーバーが配る画面) でも、判定の正規表現は目印に一致する
    raw = (Path(__file__).resolve().parents[1] / "app" / "twbdoc" / "assets" / "live.html").read_text("utf-8")
    token = re.search(r'name="twbdoc-token" content="([^"]+)"', raw).group(1)
    assert re.match(r"^__TWBDOC_TOKEN", token)
    assert "/^__TWBDOC_TOKEN/.test(TOKEN)" in raw
    # 編集の候補の読み込みの失敗を黙って無視しない
    load_edit = re.search(r"function loadEdit\(\) \{.*?\n  \}", html, re.S).group(0)
    assert ".catch(function () {})" not in load_edit and "editFail =" in load_edit
