#!/usr/bin/env bash
# macOS 用: twbdoc のスキル (app/skills 配下のすべて) を Tableau Agent (Tableau Studio) に
# インストールし、Live CI のパネル (ワークスペース拡張機能、app/studio_extension) を
# My Tableau Repository/Packages に登録する。Windows の install_skill.ps1 に当たる開発用スクリプト。
#
# 使い方: dev/macos/install_skill.sh [--destination <skills フォルダ>] [--packages <Packages フォルダ>]
# --destination だけを指定したときは、拡張機能は登録しない (テストで本物のリポジトリに書かないため)。
# スキルからは scripts/run_ci.sh (Windows の run_ci.cmd に当たる) を実行する。
# インストール後、Tableau Agent のチャットで /reload-skills を実行する。
# 拡張機能の index.html などを直したら、もう一度実行すると置き換わる。
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

destination=""
packages=""
while [ $# -gt 0 ]; do
    case "$1" in
        --destination) destination="${2:?}"; shift 2 ;;
        --packages) packages="${2:?}"; shift 2 ;;
        -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
        *) t "[エラー] 不明な引数です: $1" "[Error] Unknown argument: $1" >&2; exit 2 ;;
    esac
done

skills_root="$APP_DIR/skills"
if [ ! -d "$skills_root/twbdoc-ci" ]; then
    t "[エラー] スキルが見つかりません: $skills_root/twbdoc-ci" "[Error] Skill not found: $skills_root/twbdoc-ci" >&2
    exit 2
fi
if ! python="$(find_python)"; then
    t '[エラー] Python 3.10 以上が見つかりません。' '[Error] Python 3.10 or later was not found.' >&2
    t '  dev/macos/setup_dev.sh を実行するか、Python をインストールしてください (例: brew install python@3.12)。' \
      '  Run dev/macos/setup_dev.sh or install Python (for example: brew install python@3.12).' >&2
    exit 3
fi

if [ -z "$destination" ]; then
    repository="$(tableau_repository)"
    destination="$repository/Tableau Agent/skills"
    # Tableau のリポジトリがあるときだけ、Live CI のパネルも登録する
    if [ -z "$packages" ] && [ -d "$repository" ]; then
        packages="$repository/Packages"
    fi
fi

# すべてのスキルをコピーする (twbdoc-explain などは twbdoc-ci の run_ci.sh を使う)
installed=()
for skill in "$skills_root"/*/; do
    skill="${skill%/}"
    [ -f "$skill/SKILL.md" ] || continue
    target="$destination/$(basename "$skill")"
    mkdir -p "$target"
    cp -R "$skill/." "$target/"
    find "$target" -name '__pycache__' -type d -prune -exec rm -rf {} +
    installed+=("$target")
done
scripts_dir="$destination/twbdoc-ci/scripts"

# スキルのスクリプトが twbdoc 本体 (この app フォルダ) を見つけられるようにする
"$python" - "$scripts_dir/config.json" "$APP_DIR" "$python" <<'PY'
import json, sys
path, app, python = sys.argv[1:4]
with open(path, "w", encoding="utf-8") as f:
    json.dump({"twbdoc_app": app, "python": python}, f, ensure_ascii=False, indent=2)
PY

# Tableau Agent が実行する起動ファイル。インストール時に見つけた Python で動かす
quoted_python="$(printf '%q' "$python")"
cat > "$scripts_dir/run_ci.sh" <<SH
#!/bin/sh
exec $quoted_python "\$(dirname "\$0")/twbdoc_ci.py" "\$@"
SH
chmod +x "$scripts_dir/run_ci.sh"

for path in "${installed[@]}"; do
    t "[完了] スキルをインストールしました: $path" "[Done] Installed the skill: $path"
done
t "  使用する Python: $python" "  Python used: $python"
t '  Tableau Agent のチャットで /reload-skills を実行してください。' '  Run /reload-skills in the Tableau Agent chat.'

# Live CI のパネル (ワークスペース拡張機能)。パッケージのフォルダごと置き換える
if [ -n "$packages" ]; then
    for package in "$APP_DIR/studio_extension"/*/; do
        package="${package%/}"
        target="$packages/$(basename "$package")"
        rm -rf "$target"
        mkdir -p "$target"
        cp -R "$package/." "$target/"
        t "[完了] Live CI のパネルを登録しました: $target" "[Done] Registered the Live CI pane: $target"
    done
    t '  Tableau Studio の [拡張機能] メニューの「twbdoc Live CI」で開きます。dev/macos/live_ci.sh を起動すると表示されます。' \
      '  Open it from "twbdoc Live CI" in the Tableau Studio Extensions menu; it shows the dashboard while dev/macos/live_ci.sh runs.'
fi
