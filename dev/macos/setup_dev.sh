#!/usr/bin/env bash
# macOS 用: このリポジトリで開発・検証を始める準備をする。何度実行してもよい。
#   1. Python 3.10 以上を探し、リポジトリ直下に .venv を作る
#   2. 開発用の依存 (requirements-dev.txt) を入れる
#   3. テストを実行する (--no-test で省く)
#   4. Tableau Studio (External Client API) に接続できるかを確かめる
#
# 使い方: dev/macos/setup_dev.sh [--no-test]
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

run_tests=1
for arg in "$@"; do
    case "$arg" in
        --no-test) run_tests=0 ;;
        -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
        *) t "[エラー] 不明な引数です: $arg" "[Error] Unknown argument: $arg" >&2; exit 2 ;;
    esac
done

venv="$REPO_ROOT/.venv"
if [ ! -x "$venv/bin/python" ]; then
    # .venv はまだないので、システムの Python から探す
    if ! base="$(find_python)"; then
        t '[エラー] Python 3.10 以上が見つかりません。' '[Error] Python 3.10 or later was not found.' >&2
        t '  macOS の /usr/bin/python3 は 3.9 のことがあります。Homebrew なら brew install python@3.12 で入ります。' \
          '  /usr/bin/python3 on macOS may be 3.9. With Homebrew: brew install python@3.12' >&2
        exit 3
    fi
    t "[1/4] .venv を作ります ($base)" "[1/4] Creating .venv ($base)"
    "$base" -m venv "$venv"
else
    t '[1/4] .venv はすでにあります' '[1/4] .venv already exists'
fi
python="$venv/bin/python"
"$python" --version

t '[2/4] 開発用の依存を入れます' '[2/4] Installing development dependencies'
"$python" -m pip install --quiet --upgrade pip
"$python" -m pip install --quiet -r "$REPO_ROOT/requirements-dev.txt"

if [ "$run_tests" = 1 ]; then
    t '[3/4] テストを実行します' '[3/4] Running the tests'
    (cd "$REPO_ROOT" && "$python" -m pytest tests/ -q)
else
    t '[3/4] テストを省きました (--no-test)' '[3/4] Skipped the tests (--no-test)'
fi

t '[4/4] Tableau Studio に接続できるかを確かめます' '[4/4] Checking the connection to Tableau Studio'
if (cd "$APP_DIR" && "$python" -m twbdoc studio-status --lang "$TWBDOC_UI_LANG"); then
    t '  接続できました。' '  Connected.'
else
    t '  接続できません。Tableau Desktop (2026.3.1 以降) で Tableau Studio を開き、' \
      '  Not connected. Open Tableau Studio in Tableau Desktop (2026.3.1 or later), turn on'
    t '  ヘルプ > 設定とパフォーマンス > External Client API Access をオンにして再起動してください。' \
      '  Help > Settings & Performance > External Client API Access and restart Tableau.'
fi

echo
t '次にすること:' 'Next steps:'
t '  - スキルと Live CI のパネルを入れる: dev/macos/install_skill.sh' '  - Install the skills and the Live CI pane: dev/macos/install_skill.sh'
t '  - Live CI を起動する: dev/macos/live_ci.sh' '  - Start Live CI: dev/macos/live_ci.sh'
