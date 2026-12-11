"""Tableau Agent スキル (app/skills/twbdoc-ci/SKILL.md) の内容のテスト。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from twbdoc.ci.rules import RULE_IDS
from twbdoc.promotion import LEVELS

SKILL = Path(__file__).resolve().parents[1] / "app" / "skills" / "twbdoc-ci" / "SKILL.md"


def _fix_table_rows() -> dict[str, str]:
    """修正方法の表の 1 列目 (ルール ID) → 行全体。"""
    rows: dict[str, str] = {}
    for line in SKILL.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        for rule in re.findall(r"`([a-z0-9-]+)`", line.split("|")[1]):
            rows[rule] = line
    return rows


def test_全ルールの直し方が書かれている() -> None:
    assert set(RULE_IDS) <= set(_fix_table_rows())


def test_既存の修正に_author_calc_を案内しない() -> None:
    # author-calc は新しい計算フィールドを作るツール。既存の修正は apply-datasource (#38)
    text = SKILL.read_text(encoding="utf-8")
    assert "apply-datasource" in text and "get-datasource-xml" in text
    for rule, row in _fix_table_rows().items():
        if rule == "magic-number":  # 名前付きの定数を新しく作るときだけ使う
            continue
        assert "author-calc" not in row, rule


def test_説明文は_1024_文字以内() -> None:
    # スキルの description は 1024 文字以内 (Agent Skills の上限)
    for path in sorted(SKILL.parents[1].glob("*/SKILL.md")):
        line = next(x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith("description: "))
        assert len(line.removeprefix("description: ")) <= 1024, path.parent.name


def test_新しい計算の前に台帳を探す() -> None:
    text = SKILL.read_text(encoding="utf-8")
    section = text[text.index("### Writing a new calculated field"):text.index("### Fixing many findings")]
    assert r'\scripts\run_ci.cmd" catalog find' in section
    assert r'\scripts\run_ci.cmd" catalog apply --draft' in section
    # 下書きの形は台帳の形と一致させ、AI の書き込みは候補に限る
    from twbdoc.catalog import parse_catalog

    block = section[section.index("```json") + len("```json"):]
    draft = block[: block.index("```")]
    draft = draft.replace('"<promotion.level>"', '"aggregate"')
    draft = re.sub(r"<[^>]+>", "x", draft)
    catalog = parse_catalog(json.loads(draft))
    assert catalog.entries[0].status == "candidate"
    for key in ("certified", "deprecated", "replaced_by", "rejected", "skipped_human"):
        assert key in section, key


def test_スキルのスクリプトは_catalog_を渡す(monkeypatch) -> None:
    import importlib.util
    import sys

    import twbdoc.cli

    script = SKILL.parent / "scripts" / "twbdoc_ci.py"
    spec = importlib.util.spec_from_file_location("twbdoc_ci", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls: list[list[str]] = []
    monkeypatch.setattr(twbdoc.cli, "main", lambda args: calls.append(args) or 0)
    monkeypatch.setenv("TWBDOC_APP", str(SKILL.parents[2]))
    for argv in (["catalog", "find", "利益率"], ["catalog", "find", "x", "--catalog", "c.json"],
                 ["catalog", "scan", "folder"], ["catalog", "verify", "gm"]):
        monkeypatch.setattr(sys, "argv", ["twbdoc_ci.py", *argv])
        assert module.main() == 0
    assert calls == [
        ["catalog", "find", "利益率", "--studio"],
        ["catalog", "find", "x", "--catalog", "c.json"],
        ["catalog", "scan", "folder"],
        ["catalog", "verify", "gm", "--studio"],
    ]


def test_数値の突き合わせは記録だけで認定しない() -> None:
    text = SKILL.read_text(encoding="utf-8")
    section = text[text.index("### Comparing values"):text.index("### Fixing many findings")]
    assert r'\scripts\run_ci.cmd" catalog verify <id>' in section
    assert "Do not\n   write to the warehouse" in section
    assert "does not change `status`" in section


def test_本文に区切り線の_dash_を使わない() -> None:
    # Tableau Agent の skill-creator の規則: --- は frontmatter の開始と終了だけ
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    assert [i for i, line in enumerate(lines) if line.strip() == "---"][1:] == [
        lines.index("---", 1)
    ]


def test_質問に答えるときは_export_を使う() -> None:
    # SKILL.md が案内するキーは export の JSON に実在するものだけにする (#32)
    from test_export import CALC_KEYS, FIELD_KEYS, TOP_LEVEL_KEYS

    text = SKILL.read_text(encoding="utf-8")
    assert r'\scripts\run_ci.cmd" export' in text
    section = text[text.index("## 4. Answer questions"):]
    named = set(re.findall(r"`([a-z_]+)(?:\[\])?`", section))
    known = TOP_LEVEL_KEYS | CALC_KEYS | FIELD_KEYS | {
        "fields", "filters", "dashboards", "worksheets", "unsaved", "kind",
        "field", "calculated_field", "parameter", "unknown",
        # promotion (twbdoc.promotion)
        "level", "promotable", "blockers", "notes", "message", *LEVELS,
    }
    assert named <= known, named - known


def test_スキルのスクリプトは_export_を渡せる(monkeypatch) -> None:
    import importlib.util
    import sys

    import twbdoc.cli

    script = SKILL.parent / "scripts" / "twbdoc_ci.py"
    spec = importlib.util.spec_from_file_location("twbdoc_ci", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls: list[list[str]] = []
    monkeypatch.setattr(twbdoc.cli, "main", lambda args: calls.append(args) or 0)
    monkeypatch.setenv("TWBDOC_APP", str(SKILL.parents[2]))
    monkeypatch.setattr(sys, "argv", ["twbdoc_ci.py", "export"])
    assert module.main() == 0
    monkeypatch.setattr(sys, "argv", ["twbdoc_ci.py"])
    assert module.main() == 0
    monkeypatch.setattr(sys, "argv", ["twbdoc_ci.py", "notes", "apply", "--draft", "d.json"])
    assert module.main() == 0
    assert calls[0] == ["export", "--studio"]
    assert calls[1][:2] == ["check", "--studio"]
    assert calls[2] == ["notes", "apply", "--draft", "d.json", "--studio"]


EXPLAIN = SKILL.parents[1] / "twbdoc-explain" / "SKILL.md"


REVIEW = SKILL.parents[1] / "twbdoc-review" / "SKILL.md"
A11Y = SKILL.parents[1] / "twbdoc-a11y" / "SKILL.md"
LAUNCHER = r'"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd"'



@pytest.mark.parametrize("path", [EXPLAIN, REVIEW, A11Y], ids=["explain", "review", "a11y"])
def test_追加スキルの_frontmatter_と区切り線(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---" and lines[1] == f"name: {path.parent.name}"
    assert lines[2].startswith("description: ")
    assert [i for i, line in enumerate(lines) if line.strip() == "---"] == [0, 3]


def test_レビュースキルは_review_を読み_ワークブックを変えない() -> None:
    text = REVIEW.read_text(encoding="utf-8")
    assert f"{LAUNCHER} review" in text and "--base" in text
    # review の JSON のキーと合わせる
    for key in ("changes", "base_file", "base_summary", "resolved", "remaining", "history"):
        assert f"`{key}" in text, key
    assert "Do not change the workbook" in text


def test_まとめて直す手順は_fix_plan_の形と一致する() -> None:
    from twbdoc.ci.config import CheckConfig
    from twbdoc.ci.plan import fix_plan
    from twbdoc.model import Workbook, WorkbookMeta

    text = SKILL.read_text(encoding="utf-8")
    assert r'\scripts\run_ci.cmd" fix-plan' in text
    section = text[text.index("### Fixing many findings at once"):text.index("| rule |")]
    batches = fix_plan(Workbook(meta=WorkbookMeta(source_file="x")), (), CheckConfig())["batches"]
    for name in batches:
        assert f"batches.{name}" in section, name
    for key in ("finding_id", "datasource_name", "display_name", "calcs", "value"):
        assert f"`{key}`" in section, key
    # 1 回の承認で、データソースごとに 1 回の apply-datasource
    assert "one approval" in section and "one `apply-datasource`" in section


def test_説明スキルは_twbdoc_ci_の起動ファイルで_notes_を使う() -> None:
    text = EXPLAIN.read_text(encoding="utf-8")
    launcher = r'"<this skill folder>\..\twbdoc-ci\scripts\run_ci.cmd"'
    for command in ("notes status", "export", "notes apply --draft"):
        assert f"{launcher} {command}" in text, command
    # 人が書いた説明を守る手順と、承認前に保存しないことを書いておく
    assert "--source human" in text and "approve" in text
    # 下書きのキーは notes.json の形と一致させる
    from twbdoc.notes import parse_notes

    block = text[text.index("```json") + len("```json"):]
    sample = block[: block.index("```")]
    import json

    parse_notes(json.loads(sample))


def test_アクセシビリティスキルは_notes_に下書きし_編集タブで書き込む() -> None:
    import json

    from twbdoc.ci.a11y_rules import RULE_DASHBOARD_DESCRIPTION, RULE_READING_ORDER, RULE_SHEET_CAPTION
    from twbdoc.notes import parse_notes

    text = A11Y.read_text(encoding="utf-8")
    for command in ("notes status", "export", "notes apply --draft"):
        assert f"{LAUNCHER} {command}" in text, command
    # 人が書いた文章を守り、承認前に保存せず、ワークブックは利用者が Live CI で書き込む
    assert "--source human" in text and "approve" in text
    assert "Do not change the workbook yourself" in text and "Live CI Edit tab" in text
    for rule in (RULE_DASHBOARD_DESCRIPTION, RULE_READING_ORDER, RULE_SHEET_CAPTION):
        assert f"`{rule}`" in text, rule
    # export のキーと合わせる
    for key in ("objects", "description", "caption", "caption_shown", "color_encodings"):
        assert f"`{key}`" in text, key
    block = text[text.index("```json") + len("```json"):]
    notes = parse_notes(json.loads(block[: block.index("```")]))
    assert notes.dashboards and notes.worksheets


@pytest.mark.parametrize("name", ["twbdoc-ci", "twbdoc-explain", "twbdoc-review", "twbdoc-a11y"])
def test_macOS_の起動ファイル_run_ci_sh_を案内する(name: str) -> None:
    """macOS では dev/macos/install_skill.sh が run_ci.cmd の代わりに run_ci.sh を書き出す。"""
    text = (SKILL.parents[1] / name / "SKILL.md").read_text(encoding="utf-8")
    assert "run_ci.sh" in text
    assert "dev/macos/install_skill.sh" in text
