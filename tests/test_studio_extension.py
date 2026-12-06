"""Tableau Studio のワークスペース拡張機能 (Live CI のパネル) とライブ画面の狭い表示のテスト (#35)。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from twbdoc.commands import _watch_parser

ROOT = Path(__file__).resolve().parents[1]
EXTENSIONS = ROOT / "app" / "studio_extension"
LIVE_HTML = ROOT / "app" / "twbdoc" / "assets" / "live.html"
NS = {"t": "http://www.tableau.com/xml/extension_manifest"}


def _packages() -> list[Path]:
    return sorted(p for p in EXTENSIONS.iterdir() if p.is_dir())


@pytest.fixture(params=_packages(), ids=lambda p: p.name)
def package(request) -> Path:
    return request.param


class TestPackage:
    def test_パッケージは_1_つ(self) -> None:
        assert [p.name for p in _packages()] == ["io.github.konpuku.twbdoc-live-ci"]

    def test_id_がフォルダ名_manifest_trex_でそろう(self, package: Path) -> None:
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["id"] == package.name
        root = ET.parse(package / "extensions" / "ext.trex").getroot()
        extension = root.find("t:workspace-extension", NS)
        assert extension is not None and extension.get("id") == package.name
        assert extension.get("extension-version") == manifest["version"]

    def test_サイドパネルで開き_表示する_HTML_がある(self, package: Path) -> None:
        root = ET.parse(package / "extensions" / "ext.trex").getroot()
        url = root.findtext("t:workspace-extension/t:source-location/t:url", namespaces=NS)
        assert (package / "content" / url).is_file()
        assert root.findall(".//t:on-click/t:side-pane", NS)

    def test_ライブ画面のサーバーを_iframe_で表示する(self, package: Path) -> None:
        html = (package / "content" / "ext" / "index.html").read_text(encoding="utf-8")
        port = _watch_parser().get_default("port")
        assert f'"http://127.0.0.1:{port}/"' in html
        assert 'allow="clipboard-write"' in html
        # 外部のスクリプトを読まない (オフラインの社内 PC でも動く)
        assert not re.search(r"<script[^>]+src=", html)
        assert "live_ci.bat" in html


class TestLiveHtmlNarrow:
    def _html(self) -> str:
        return LIVE_HTML.read_text(encoding="utf-8")

    def test_幅_600px_未満で狭い表示に切り替える(self) -> None:
        html = self._html()
        assert 'matchMedia("(max-width: 599px)")' in html
        assert "html.narrow .strip" in html and "html.narrow .tabs" in html
        # 監視は上下に積み、依存関係の一覧はプルダウンにする
        assert "html.narrow .mon { display: block; height: auto; }" in html
        assert "html.narrow .lin-select { display: block; }" in html

    def test_タブは監視_依存関係_設計書_編集(self) -> None:
        html = self._html()
        assert re.findall(r'data-tab="(\w+)"', html) == ["monitor", "lineage", "spec", "edit"]
        for tab in ("monitor", "lineage", "spec", "edit"):
            assert f'id="tab-{tab}"' in html

    def test_監視タブに検出と変更履歴を同時に出す(self) -> None:
        html = self._html()
        monitor = html[html.index('id="tab-monitor"'):html.index('id="tab-lineage"')]
        assert 'id="findings"' in monitor and 'id="history"' in monitor

    def test_検出は種類ごとにまとめ_詳細はクリックで開く(self) -> None:
        html = self._html()
        assert "f.category || f.rule" in html  # 種類 (category) ごとの行
        assert 'class: "chip' in html and "findingDetail(f)" in html

    def test_依存関係タブは_api_lineage_を使う(self) -> None:
        html = self._html()
        assert 'fetch("/api/lineage"' in html
        assert "focusLayout" in html and "wholeLayout" in html
        # 更新前のサーバー (/api/lineage が 404) では、待機中のままにせず起動し直すよう案内する
        assert "lineageStale = r.status === 404" in html and "L.lineageStale" in html

    def test_依存関係の図は幅に収まらなければ上から下に並べる(self) -> None:
        html = self._html()
        assert "function layoutGraph(layers, avail)" in html
        assert "wide <= avail" in html and "vertical: true" in html
        # 幅が変わったら描き直す
        assert "drawGraph(lineageGraph); }, 150);" in html

    def test_図のクリックは情報だけを切り替え_ダブルクリックで中心を移す(self) -> None:
        html = self._html()
        assert 'node.addEventListener("click", function () { selectLineage(id); });' in html
        assert 'node.addEventListener("dblclick", function () { centerLineage(id); });' in html
        # 情報欄から中心を移せる。狭い表示では情報欄を画面の下に固定する
        assert "L.center" in html and "L.clickHint" in html
        assert "html.narrow .lin-info { position: sticky; bottom: 0;" in html

    def test_日本語と英語の文言のキーがそろっている(self) -> None:
        html = self._html()
        ja = html[html.index("    ja: {"):html.index("    en: {")]
        en = html[html.index("    en: {"):html.index("  var L = I18N.ja")]
        key = re.compile(r"(?:^|[{,]\s*)(\w+): ", re.M)
        assert sorted(set(key.findall(ja))) == sorted(set(key.findall(en)))

    def test_設計書はブラウザで開くリンクにする(self) -> None:
        html = self._html()
        assert 'id="spec-open" href="/spec.html" target="_blank"' in html
        assert "html.narrow #spec { display: none; }" in html

    def test_指摘ごとに_Agent_への依頼文をコピーできる(self) -> None:
        html = self._html()
        prompts = re.findall(r'prompt: "([^"\n]*)"', html)
        assert len(prompts) == 2  # 日本語と英語
        for prompt in prompts:
            assert "twbdoc-ci" in prompt
            for key in ("{target}", "{message}", "{rule}", "{id}"):
                assert key in prompt
        assert "navigator.clipboard" in html and 'execCommand("copy")' in html

    def test_台帳のルールは台帳に合わせる依頼文にする(self) -> None:
        html = self._html()
        prompts = re.findall(r'catalogPrompt: "([^"\n]*)"', html)
        assert len(prompts) == 2
        for prompt in prompts:
            assert "twbdoc-catalog.json" in prompt
            for key in ("{target}", "{message}", "{rule}", "{id}"):
                assert key in prompt
        assert 'f.rule.indexOf("catalog-") === 0' in html
        assert "state.catalog" in html
