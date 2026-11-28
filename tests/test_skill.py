"""Tableau Agent スキル (app/skills/twbdoc-ci/SKILL.md) の内容のテスト。"""

from __future__ import annotations

import re
from pathlib import Path

from twbdoc.ci.rules import RULE_IDS

SKILL = Path(__file__).resolve().parents[1] / "app" / "skills" / "twbdoc-ci" / "SKILL.md"


def _fix_table_rows() -> dict[str, str]:
    """修正方法の表の 1 列目 (ルール ID) → 行全体。"""
    rows: dict[str, str] = {}
    for line in SKILL.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        for rule in re.findall(r"`([a-z-]+)`", line.split("|")[1]):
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


def test_説明スキルの_frontmatter_と区切り線() -> None:
    lines = EXPLAIN.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---" and lines[1] == "name: twbdoc-explain"
    assert lines[2].startswith("description: ")
    assert [i for i, line in enumerate(lines) if line.strip() == "---"] == [0, 3]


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
