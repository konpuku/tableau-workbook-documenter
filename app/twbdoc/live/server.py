"""ライブダッシュボードのローカル HTTP サーバー (127.0.0.1 のみ)。

    GET /               ダッシュボード (assets/live.html)
    GET /events         Server-Sent Events。状態が変わると "update" を送る
    GET /api/state      状態 (接続・検出・変更履歴)
    GET /api/findings   CI レポート (python -m twbdoc check --format json と同形式)
    GET /api/lineage    依存関係タブのノードとエッジ (renderers/lineage.py の lineage_graph)
    GET /spec.html      最新の設計書 HTML
    GET /spec.md        最新の設計書 Markdown
    GET /api/edit       編集の候補 (計算フィールド・重複のまとまり・元に戻せるか)
    POST /api/edit/preview | apply | undo | cancel
                        編集 (live/editor.py)。人が画面で確認したときだけ書き込む

DNS リバインディング対策として Host ヘッダーが localhost 系のときだけ応答する。
書き込みの要求 (POST) は、さらに次をすべて満たすときだけ受け付ける (他のサイトからの要求を拒む):
JSON の Content-Type、同じオリジン (Origin ヘッダーがあれば)、画面に埋め込んだトークン。
"""

from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..edits import EditError
from ..theme import DEFAULT_SETTINGS, THEME_SCRIPT, ThemeSettings, page_css
from .editor import LiveEditor
from .runner import LiveRunner
from .studio import StudioError

ASSET_PATH = Path(__file__).resolve().parents[1] / "assets" / "live.html"
SSE_HEARTBEAT_SECONDS = 15.0
_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
_THEME_MARK = b"/*twbdoc-theme*/"
_THEME_SCRIPT_MARK = b"/*twbdoc-theme-script*/"
_THEME_DEFAULT_MARK = b"__TWBDOC_THEME__"
_TOKEN_MARK = b"__TWBDOC_TOKEN__"
TOKEN_HEADER = "X-Twbdoc-Token"
MAX_POST_BYTES = 64 * 1024


def dashboard_html(token: str = "", theme: ThemeSettings = DEFAULT_SETTINGS) -> bytes:
    """ダッシュボードの HTML に、modest-ui とテーマの CSS・テーマの切り替え・書き込み用のトークンを差し込んで返す。"""
    html = ASSET_PATH.read_bytes().replace(_THEME_MARK, page_css(theme).encode("utf-8"), 1)
    html = html.replace(_THEME_SCRIPT_MARK, THEME_SCRIPT.encode("utf-8"), 1)
    html = html.replace(_THEME_DEFAULT_MARK, theme.default.encode("ascii"))
    return html.replace(_TOKEN_MARK, token.encode("ascii"), 1)


def make_handler(
    runner: LiveRunner, editor: LiveEditor | None = None, token: str | None = None
) -> type[BaseHTTPRequestHandler]:
    editor = editor or LiveEditor(runner)
    token = token or secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        server_version = "twbdoc-live"

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return  # コンソールを汚さない

        def do_GET(self) -> None:  # noqa: N802
            if not self._host_allowed():
                self._send(403, "text/plain; charset=utf-8", b"forbidden")
                return
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self._send(200, "text/html; charset=utf-8", dashboard_html(token, runner.config.theme))
            elif path == "/api/state":
                self._send_json(runner.snapshot_state())
            elif path == "/api/findings":
                self._send_json(runner.report())
            elif path == "/api/lineage":
                self._send_json(runner.lineage())
            elif path == "/spec.html":
                body = runner.spec("html") or "<p>waiting for the workbook…</p>"
                self._send(200, "text/html; charset=utf-8", body.encode("utf-8"))
            elif path == "/spec.md":
                self._send(200, "text/markdown; charset=utf-8", runner.spec("md").encode("utf-8"))
            elif path == "/events":
                self._stream_events()
            elif path == "/api/edit":
                self._send_json(editor.candidates())
            else:
                self._send(404, "text/plain; charset=utf-8", b"not found")

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            actions = {
                "/api/edit/preview": lambda body: editor.preview(body),
                "/api/edit/apply": lambda body: editor.apply(str(body.get("id") or "")),
                "/api/edit/undo": lambda body: editor.undo(),
                "/api/edit/cancel": lambda body: editor.cancel(),
            }
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_POST_BYTES:
                self.close_connection = True
                self._send_json({"ok": False, "error": "bad request"}, 400)
                return
            # 断る場合も本文は先に読み切る (読み残すと Windows では接続が中断され、応答が届かない)
            raw = self.rfile.read(length)
            if not self._host_allowed() or not self._write_allowed():
                self._send_json({"ok": False, "error": "forbidden"}, 403)
                return
            if path not in actions:
                self._send_json({"ok": False, "error": "not found"}, 404)
                return
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                body = None
            if not isinstance(body, dict):
                self._send_json({"ok": False, "error": "bad request"}, 400)
                return
            try:
                self._send_json(actions[path](body))
            except (EditError, StudioError) as error:
                self._send_json({"ok": False, "error": str(error)}, 409)

        def _write_allowed(self) -> bool:
            content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                return False
            if not secrets.compare_digest(self.headers.get(TOKEN_HEADER) or "", token):
                return False
            origin = self.headers.get("Origin")
            if origin is not None:
                host = (self.headers.get("Host") or "").strip()
                if origin != f"http://{host}":
                    return False
            return True

        def _host_allowed(self) -> bool:
            host = (self.headers.get("Host") or "").strip()
            if host.startswith("["):
                name = host.split("]", 1)[0] + "]"
            else:
                name = host.rsplit(":", 1)[0] if ":" in host else host
            return name in _ALLOWED_HOSTS

        def _send_json(self, data: dict, status: int = 200) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send(status, "application/json; charset=utf-8", body)

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _stream_events(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            version = -1
            try:
                while True:
                    current = runner.wait_for_change(version, SSE_HEARTBEAT_SECONDS)
                    if current != version:
                        version = current
                        self.wfile.write(f"event: update\ndata: {version}\n\n".encode())
                    else:
                        self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                    if runner.stopped:
                        return
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

    return Handler


class LiveServer:
    def __init__(self, runner: LiveRunner, port: int = 8765, host: str = "127.0.0.1") -> None:
        self.runner = runner
        self.httpd = ThreadingHTTPServer((host, port), make_handler(runner))
        self.httpd.daemon_threads = True
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self.httpd.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def start(self) -> None:
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.runner.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
