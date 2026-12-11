"""起動スクリプト (bat/ps1) のエンコーディング・構成検査。

Windows PowerShell 5.1 は BOM なしの .ps1 を ANSI (cp932) として読むため、
日本語文字列が壊れて構文エラーになる。ps1 は必ず UTF-8 BOM 付きで保存する。
逆に .bat は BOM があると cmd.exe が 1 行目を誤認識するため BOM なしとする。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
PYTHON_DIR = ROOT_DIR / "app" / "python"
UTF8_BOM = b"\xef\xbb\xbf"


class TestScriptEncodings:
    def test_全ての_ps1_は_UTF8_BOM_付き(self) -> None:
        ps1_files = list(ROOT_DIR.rglob("*.ps1"))
        assert ps1_files, "ps1 ファイルが見つかりません"
        for ps1 in ps1_files:
            if "python" in ps1.parts:  # 同梱 Python 内は対象外
                continue
            # 隠しフォルダ (開発用の .venv の Activate.ps1 など) は対象外
            if any(part.startswith(".") for part in ps1.relative_to(ROOT_DIR).parts):
                continue
            raw = ps1.read_bytes()
            assert raw.startswith(UTF8_BOM), (
                f"{ps1.name} は UTF-8 BOM 付きで保存してください "
                "(Windows PowerShell 5.1 の文字化け対策)"
            )
            raw.decode("utf-8-sig")

    def test_bat_は_BOM_なし(self) -> None:
        bat_files = list(ROOT_DIR.glob("*.bat"))
        assert bat_files, "bat ファイルが見つかりません"
        for bat in bat_files:
            raw = bat.read_bytes()
            assert not raw.startswith(UTF8_BOM), (
                f"{bat.name} に BOM を付けないでください "
                "(cmd.exe が 1 行目を誤認識するため)"
            )
            raw.decode("utf-8")


class TestLayout:
    def test_bat_のフォルダに_ps1_を置かない(self) -> None:
        """ビジネスユーザー向けに、bat のあるフォルダは bat + フォルダ構成を保つ。"""
        assert not list(ROOT_DIR.glob("*.ps1")), (
            "ps1 は app/ フォルダに置いてください (bat のあるフォルダには置かない)"
        )
        assert (ROOT_DIR / "app" / "generate_doc.ps1").exists()
        assert (ROOT_DIR / "app" / "twbdoc" / "__main__.py").exists()

    def test_bat_は_app_内の_ps1_を呼ぶ(self) -> None:
        content = (ROOT_DIR / "generate_doc.bat").read_text(encoding="utf-8")
        assert "app\\generate_doc.ps1" in content

    @pytest.mark.parametrize(
        ("bat", "ps1"),
        [
            ("generate_doc.bat", "generate_doc.ps1"),
            ("live_ci.bat", "live_ci.ps1"),
            ("install_skill.bat", "install_skill.ps1"),
        ],
    )
    def test_利用者向けの_bat_がそろっている(self, bat: str, ps1: str) -> None:
        content = (ROOT_DIR / bat).read_text(encoding="utf-8")
        assert f"app\\{ps1}" in content
        assert (ROOT_DIR / "app" / ps1).exists()

    def test_すべての_bat_が呼ぶ_ps1_が実在する(self) -> None:
        for bat in ROOT_DIR.glob("*.bat"):
            content = bat.read_text(encoding="utf-8")
            for name in re.findall(r"app\\([\w.-]+\.ps1)", content):
                assert (ROOT_DIR / "app" / name).exists(), f"{bat.name}: app/{name}"

    def test_Tableau_Agent_スキルは_app_配下にある(self) -> None:
        """配布用 zip は app フォルダを丸ごと入れるため、スキルも app 配下に置く。"""
        skill = ROOT_DIR / "app" / "skills" / "twbdoc-ci"
        assert (skill / "SKILL.md").exists()
        assert (skill / "scripts" / "twbdoc_ci.py").exists()
        assert not (ROOT_DIR / "skills").exists()


class TestDistribution:
    """配布用 zip (build_distribution.ps1) に利用者向けのファイルが入ること。"""

    def _script(self) -> str:
        return (ROOT_DIR / "app" / "build_distribution.ps1").read_text(
            encoding="utf-8-sig"
        )

    def test_ルートの_bat_をすべて含める(self) -> None:
        script = self._script()
        assert "Get-ChildItem $rootDir -Filter '*.bat'" in script
        # bat を名前で列挙しない (bat を追加したときの入れ忘れを防ぐ)
        assert "'generate_doc.bat'" not in script

    def test_app_フォルダを丸ごと含める(self) -> None:
        assert "Copy-Item $scriptDir $appDest -Recurse" in self._script()

    def _agent_only_paths(self) -> list[str]:
        block = re.search(r"\$AgentOnlyPaths = @\((.*?)\)", self._script(), re.DOTALL)
        assert block, "$AgentOnlyPaths が見つかりません"
        return re.findall(r"'([^']+)'", block.group(1))

    def test_版は単体版と_Agent_版で既定は単体版(self) -> None:
        script = self._script()
        assert "[ValidateSet('Standalone', 'Agent')]" in script
        assert "[string]$Edition = 'Standalone'" in script
        assert "-$editionSlug-$suffix-win64.zip" in script

    def test_Agent_版だけのファイルが存在する(self) -> None:
        paths = self._agent_only_paths()
        assert {"install_skill.bat", r"app\install_skill.ps1", r"app\skills", r"app\studio_extension"} <= set(paths)
        for relative in paths:
            assert (ROOT_DIR / relative.replace("\\", "/")).exists(), relative

    def test_Agent_連携のファイルはすべて_Agent_版だけに入る(self) -> None:
        """スキル関係のファイルを足したときに、単体版へ紛れ込まないようにする。"""
        covered = [ROOT_DIR / p.replace("\\", "/") for p in self._agent_only_paths()]
        candidates = [
            *ROOT_DIR.glob("*skill*"),
            *(ROOT_DIR / "app").glob("*skill*"),
        ]
        for path in candidates:
            assert any(path == c or c in path.parents for c in covered), path

    def test_リリースの確認が版ごとの中身と一致する(self) -> None:
        workflow = (ROOT_DIR / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        assert "-Edition Standalone" in workflow and "-Edition Agent" in workflow
        assert "Expected 4 zip files" in workflow
        block = re.search(r"\$agentOnly = @\((.*?)\)", workflow, re.DOTALL)
        assert block
        listed = re.findall(r'"\$root/([^"]+)"', block.group(1))
        prefixes = [p.replace("\\", "/") for p in self._agent_only_paths()]
        for entry in listed:
            assert any(entry == p or entry.startswith(p + "/") for p in prefixes), entry


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell が必要")
class TestInstallSkill:
    def test_run_ci_cmd_と_config_を書き出す(self, tmp_path: Path) -> None:
        result = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ROOT_DIR / "app" / "install_skill.ps1"),
                "-Destination", str(tmp_path),
                "-PackagesDestination", str(tmp_path / "Packages"),
            ],
            capture_output=True,
            timeout=120,
        )
        assert result.returncode == 0, (result.stdout + result.stderr).decode(
            "utf-8", "replace"
        )
        skill = tmp_path / "twbdoc-ci"
        assert (skill / "SKILL.md").exists()
        # app/skills 配下のスキルはすべて入る (twbdoc-explain は twbdoc-ci の run_ci.cmd を使う)
        assert (tmp_path / "twbdoc-explain" / "SKILL.md").exists()
        assert (tmp_path / "twbdoc-review" / "SKILL.md").exists()
        # Live CI のパネル (ワークスペース拡張機能) も登録する
        package = tmp_path / "Packages" / "io.github.konpuku.twbdoc-live-ci"
        assert (package / "extensions" / "ext.trex").exists()
        assert (package / "content" / "ext" / "index.html").exists()
        config = json.loads(
            (skill / "scripts" / "config.json").read_text(encoding="utf-8")
        )
        assert Path(config["twbdoc_app"]) == ROOT_DIR / "app"
        assert Path(config["python"]).exists()
        run_cmd = (skill / "scripts" / "run_ci.cmd").read_bytes()
        assert not run_cmd.startswith(UTF8_BOM)
        text = run_cmd.decode("utf-8")
        assert "chcp 65001" in text
        assert config["python"] in text
        assert "twbdoc_ci.py" in text


MACOS_DEV_DIR = ROOT_DIR / "dev" / "macos"
MACOS_SCRIPTS = ("install_skill.sh", "live_ci.sh", "setup_dev.sh")


class TestMacosDevScripts:
    """macOS で Tableau Studio の検証と拡張機能の開発をするための開発用スクリプト (dev/macos)。"""

    def test_シェルスクリプトは_LF_で_BOM_なし(self) -> None:
        for path in MACOS_DEV_DIR.glob("*.sh"):
            raw = path.read_bytes()
            assert not raw.startswith(UTF8_BOM), path.name
            assert b"\r\n" not in raw, f"{path.name} の改行は LF にしてください"
            raw.decode("utf-8")

    def test_起動するスクリプトは_bash_で実行できる(self) -> None:
        for name in MACOS_SCRIPTS:
            path = MACOS_DEV_DIR / name
            assert path.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash\n"), name
            if sys.platform != "win32":
                assert os.access(path, os.X_OK), f"{name} に実行権限を付けてください"

    def test_配布_zip_には入らない(self) -> None:
        """配布 zip はルートの bat・README・LICENSE と app フォルダだけを含む。"""
        assert ROOT_DIR / "app" not in MACOS_DEV_DIR.parents
        assert not list(ROOT_DIR.glob("*.sh")) and not list((ROOT_DIR / "app").glob("*.sh"))

    @pytest.mark.skipif(sys.platform == "win32", reason="bash が必要")
    def test_install_skill_sh_が_run_ci_sh_と_config_を書き出す(self, tmp_path: Path) -> None:
        destination = tmp_path / "skills dir"  # 空白を含むパスでも動く
        result = subprocess.run(
            [
                "bash", str(MACOS_DEV_DIR / "install_skill.sh"),
                "--destination", str(destination),
                "--packages", str(tmp_path / "Packages"),
            ],
            capture_output=True,
            timeout=120,
        )
        assert result.returncode == 0, (result.stdout + result.stderr).decode(
            "utf-8", "replace"
        )
        for skill in ("twbdoc-ci", "twbdoc-explain", "twbdoc-review", "twbdoc-a11y"):
            assert (destination / skill / "SKILL.md").exists(), skill
        package = tmp_path / "Packages" / "io.github.konpuku.twbdoc-live-ci"
        assert (package / "extensions" / "ext.trex").exists()
        assert (package / "content" / "ext" / "index.html").exists()
        scripts = destination / "twbdoc-ci" / "scripts"
        config = json.loads((scripts / "config.json").read_text(encoding="utf-8"))
        assert Path(config["twbdoc_app"]) == ROOT_DIR / "app"
        assert Path(config["python"]).exists()
        run_ci = scripts / "run_ci.sh"
        assert os.access(run_ci, os.X_OK)
        assert "twbdoc_ci.py" in run_ci.read_text(encoding="utf-8")
        # Studio が起動していなければ (発見ファイルがなければ) 終了コード 6
        empty = tmp_path / "no-studio"
        empty.mkdir()
        env = {**os.environ, "TABLEAU_EXTERNAL_API_DISCOVERY_DIR": str(empty)}
        run = subprocess.run([str(run_ci)], capture_output=True, timeout=120, env=env)
        assert run.returncode == 6, (run.stdout + run.stderr).decode("utf-8", "replace")

    @pytest.mark.skipif(sys.platform == "win32", reason="bash が必要")
    def test_live_ci_sh_は_Studio_もファイルもなければ使い方を出して終わる(
        self, tmp_path: Path
    ) -> None:
        env = {
            **os.environ,
            "TABLEAU_EXTERNAL_API_DISCOVERY_DIR": str(tmp_path),
            "TWBDOC_LANG": "en",
            "TWBDOC_NO_DIALOG": "1",  # macOS でファイル選択のダイアログを出さない
        }
        result = subprocess.run(
            ["bash", str(MACOS_DEV_DIR / "live_ci.sh")],
            capture_output=True,
            timeout=120,
            env=env,
            stdin=subprocess.DEVNULL,
        )
        assert result.returncode == 2
        assert b"No workbook was chosen" in result.stdout


class TestBundledPythonEncryptionSafety:
    """同梱 Python に、社内のファイル暗号化ソフトの対象になりやすい
    拡張子 (.zip / .txt) を残さない。暗号化されると Python が起動できなくなる。
    """

    def _require_bundled_python(self) -> None:
        if not PYTHON_DIR.is_dir():
            pytest.skip("同梱 Python は未配置です (setup_python.ps1 で作成)")

    def test_標準ライブラリの_zip_を含めない(self) -> None:
        self._require_bundled_python()
        assert not list(PYTHON_DIR.glob("python*.zip")), (
            "標準ライブラリは Lib フォルダへ展開してください "
            "(.zip のままだと暗号化ソフトで起動不能になる)"
        )
        assert (PYTHON_DIR / "Lib" / "encodings").is_dir()

    def test_txt_を含めない(self) -> None:
        self._require_bundled_python()
        assert not list(PYTHON_DIR.rglob("*.txt")), (
            ".txt は .dat にリネームしてください (暗号化ソフト対策)"
        )

    def test_pth_の先頭が_Lib(self) -> None:
        self._require_bundled_python()
        pth = next(PYTHON_DIR.glob("python*._pth"))
        lines = pth.read_text(encoding="ascii").split()
        assert lines[0] == "Lib"


class TestEncryptionGuidance:
    def test_起動スクリプトに標準ライブラリの事前確認がある(self) -> None:
        content = (ROOT_DIR / "app" / "generate_doc.ps1").read_text(
            encoding="utf-8-sig"
        )
        assert "import encodings" in content
        assert "exit 4" in content


class TestLiveCiLauncher:
    """live_ci.ps1: Studio が使えなければ保存済みファイルの監視に切り替える。"""

    def _script(self) -> str:
        return (ROOT_DIR / "app" / "live_ci.ps1").read_text(encoding="utf-8-sig")

    def test_引数なしは_Studio_の状態を確かめる(self) -> None:
        script = self._script()
        assert "studio-status" in script
        assert "$probe.Available" in script

    def test_Studio_が無ければファイル選択に切り替える(self) -> None:
        script = self._script()
        assert "System.Windows.Forms.OpenFileDialog" in script
        assert "*.twbx;*.twb" in script
        # キャンセル時は使い方を出して終了する
        assert "exit 2" in script

    def test_オプションだけでも_Studio_の状態を確かめる(self) -> None:
        # ワークブックの有無で判定する (引数の有無ではない)
        assert "$hasWorkbook" in self._script()

    def test_引数を高度なスクリプトとして受けない(self) -> None:
        """[Parameter()] があると --out が -OutVariable と解釈されてエラーになる。"""
        script = self._script()
        assert "[Parameter(" not in script
        assert "$WatchArgs = @($args)" in script

    def test_ファイル選択ダイアログを最前面に出す(self) -> None:
        script = self._script()
        assert "$owner.TopMost = $true" in script
        assert "$owner.Show()" in script

    def test_Python_の出力を_UTF8_で受け取る(self) -> None:
        assert "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8" in self._script()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell が必要")
    def test_構文エラーがない(self) -> None:
        command = (
            "$e=$null; $null=[System.Management.Automation.Language.Parser]::ParseFile("
            f"'{ROOT_DIR / 'app' / 'live_ci.ps1'}',[ref]$null,[ref]$e); $e.Count"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True, text=True, timeout=60,
        )
        assert result.stdout.strip() == "0", result.stdout + result.stderr
