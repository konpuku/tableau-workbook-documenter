"""HTML 変換 (renderers/html.py) のテスト。"""

from __future__ import annotations

from twbdoc.i18n import EN
from twbdoc.renderers.html import render_html


class TestRenderHtml:
    def test_見出しにアンカーidが付く(self) -> None:
        html = render_html("## 1. ワークブック概要\n", "t")
        assert '<h2 id="1-ワークブック概要">1. ワークブック概要</h2>' in html

    def test_重複見出しは連番アンカーになる(self) -> None:
        html = render_html("## 同名\n\n### 同名\n", "t")
        assert '<h2 id="同名">' in html
        assert '<h3 id="同名-1">' in html

    def test_h4はアンカーなし(self) -> None:
        html = render_html("#### 接続\n", "t")
        assert "<h4>接続</h4>" in html

    def test_テーブルが変換される(self) -> None:
        markdown = "| 項目 | 値 |\n|---|---|\n| 名前 | A\\|B |\n"
        html = render_html(markdown, "t")
        assert "<th>項目</th>" in html
        assert "<td>A|B</td>" in html

    def test_入れ子リストが変換される(self) -> None:
        markdown = "- 親\n  - 子\n- 親2\n"
        html = render_html(markdown, "t")
        assert html.index("<li>親</li>") < html.index("<ul>\n<li>子</li>")
        assert "<li>親2</li>" in html

    def test_mermaidフェンスはpre_mermaidになる(self) -> None:
        markdown = "```mermaid\ngraph LR\n    a --> b\n```\n"
        html = render_html(markdown, "t")
        assert '<pre class="mermaid">graph LR\n    a --&gt; b</pre>' in html
        assert "mermaid.initialize" in html

    def test_数式フェンスはコードブロックになる(self) -> None:
        markdown = "```\nSUM([利益]) > 0\n```\n"
        html = render_html(markdown, "t")
        assert "<pre><code>SUM([利益]) &gt; 0</code></pre>" in html

    def test_リンクが変換される(self) -> None:
        html = render_html("- [8. 計算フィールド](#8-計算フィールド)\n", "t")
        assert '<a href="#8-計算フィールド">8. 計算フィールド</a>' in html

    def test_画像はローダーでdata_URIになる(self) -> None:
        html = render_html(
            "![goal](images/goal.png)\n",
            "t",
            load_image=lambda src: f"data:image/png;base64,AAAA:{src}",
        )
        assert 'src="data:image/png;base64,AAAA:images/goal.png"' in html

    def test_ローダーがNoneを返すと元パスのまま(self) -> None:
        html = render_html("![goal](images/goal.png)\n", "t", load_image=lambda _: None)
        assert 'src="images/goal.png"' in html

    def test_テキストはエスケープされる(self) -> None:
        html = render_html("A<B>&C\n", "t")
        assert "<p>A&lt;B&gt;&amp;C</p>" in html

    def test_タイトルとmermaid同梱(self) -> None:
        html = render_html("# x\n", "設計書タイトル")
        assert "<title>設計書タイトル</title>" in html
        assert 'securityLevel: "loose"' in html
        assert len(html) > 1_000_000  # mermaid.min.js がインラインされている


class TestBrief:
    """相談・引き継ぎ用のまとめ (言語 brief のフェンス)。"""

    MARKDOWN = "```brief\n■ データ (1)\n- 売上: Excel\n  接続先: C:/data/<売上>.xlsx\n```\n"

    def test_コピーボタンと接続先のチェックボックスになる(self) -> None:
        html = render_html(self.MARKDOWN, "t")
        assert '<div class="brief">' in html
        assert '<button type="button" class="brief-copy mdst-button--solid"' in html
        assert '>コピー</button>' in html
        assert '<input type="checkbox" class="brief-conn" checked>接続先を含める' in html
        assert 'role="status"' in html

    def test_接続先の行にconnクラスが付きエスケープされる(self) -> None:
        html = render_html(self.MARKDOWN, "t")
        assert '<span class="conn">  接続先: C:/data/&lt;売上&gt;.xlsx\n</span>' in html
        assert "<span>- 売上: Excel\n</span>" in html

    def test_スクリプトは外部を読み込まない(self) -> None:
        html = render_html(self.MARKDOWN, "t")
        start = html.index("document.querySelectorAll('.brief')")
        script = html[html.rindex("<script>", 0, start) : html.index("</script>", start)]
        assert "src=" not in script
        assert "http" not in script
        assert "fetch(" not in script
        assert "execCommand('copy')" in script

    def test_英語の文言(self) -> None:
        html = render_html(self.MARKDOWN.replace("接続先", "Connection"), "t", t=EN)
        assert ">Copy</button>" in html
        assert "Include connections" in html
        assert '<span class="conn">  Connection: ' in html

    def test_まとめがなければスクリプトを入れない(self) -> None:
        html = render_html("```\nSUM([売上])\n```\n", "t")
        assert "<pre><code>SUM([売上])</code></pre>" in html
        assert "querySelectorAll('.brief')" not in html
