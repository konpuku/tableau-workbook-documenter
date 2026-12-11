#!/usr/bin/env bash
# macOS 用: twbdoc Live CI を起動する (ワークブックの編集を検査し続ける)。
# Windows の live_ci.ps1 に当たる開発用スクリプト。
#
# 使い方:
#   dev/macos/live_ci.sh                 Tableau Studio に接続できればそれを監視 (保存前の編集も検知)。
#                                        接続できなければ、選んだ保存済みワークブックを監視する
#   dev/macos/live_ci.sh <file.twbx>     保存済みファイルを監視 (保存するたびに更新)
#   dev/macos/live_ci.sh --location <file.twbx>
#                                        Tableau Studio で開いている .twbx を監視し、notes.json・出力・台帳は
#                                        その .twbx の隣を使う
#   その他のオプションは python -m twbdoc watch --help を参照
# 環境変数 TWBDOC_NO_DIALOG=1 で、ワークブックを選ぶダイアログを出さない。
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

case "${1:-}" in
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
esac

if ! python="$(find_python)"; then
    t '[エラー] Python 3.10 以上が見つかりません。' '[Error] Python 3.10 or later was not found.' >&2
    exit 3
fi
cd "$APP_DIR"

# ワークブックが指定されていなければ (--port 等のオプションだけでも) Studio の状態を確かめる。
# --location <.twbx> は Studio で開いている .twbx の保存先なので、監視するファイルには数えない
has_workbook=0
skip_next=0
for arg in "$@"; do
    if [ "$skip_next" = 1 ]; then skip_next=0; continue; fi
    case "$arg" in
        --location) skip_next=1 ;;
        --location=*) ;;
        *.twbx|*.twb|*.TWBX|*.TWB) has_workbook=1 ;;
    esac
done

if [ "$has_workbook" = 0 ]; then
    if status="$("$python" -m twbdoc studio-status --lang "$TWBDOC_UI_LANG" 2>/dev/null)"; then
        title="$(printf '%s' "$status" | "$python" -c 'import json,sys; print(json.load(sys.stdin).get("workbook") or "")' 2>/dev/null || true)"
        t "Tableau Studio で開いているワークブックを監視します: $title" "Watching the workbook open in Tableau Studio: $title"
        t '  保存前の編集も数秒で反映されます。' '  Unsaved edits show up within seconds.'
    else
        reason="$(printf '%s' "${status:-}" | "$python" -c 'import json,sys; print(json.load(sys.stdin).get("reason") or "")' 2>/dev/null || true)"
        [ -n "$reason" ] || reason="$(t 'Tableau Studio に接続できません。' 'Cannot connect to Tableau Studio.')"
        printf '%s\n' "$reason" >&2
        t '保存済みのワークブックを選んで監視します。保存するたびに結果が更新されます。' \
          'Choose a saved workbook to watch. The results update every time you save it.'
        file=""
        # TWBDOC_NO_DIALOG=1 ならダイアログを出さない (テストで止まらないため)
        if [ -z "${TWBDOC_NO_DIALOG:-}" ] && command -v osascript >/dev/null 2>&1; then
            prompt="$(t '監視するワークブックを選択' 'Choose a workbook to watch')"
            file="$(osascript -e "POSIX path of (choose file with prompt \"$prompt\" of type {\"twbx\", \"twb\"})" 2>/dev/null || true)"
        fi
        if [ -z "$file" ]; then
            echo
            t 'ワークブックが選ばれなかったため終了します。使い方:' 'No workbook was chosen, so Live CI will stop. How to use it:'
            t '  - dev/macos/live_ci.sh <file.twbx> のようにワークブックを指定する' '  - Pass a workbook: dev/macos/live_ci.sh <file.twbx>'
            t '  - Tableau Studio (Tableau Plus) では、ヘルプ > 設定とパフォーマンス > External Client API Access をオンにして再起動すると、保存前の編集も監視できます' \
              '  - With Tableau Studio (Tableau Plus), turn on Help > Settings & Performance > External Client API Access and restart Tableau to watch unsaved edits too'
            exit 2
        fi
        t "監視するワークブック: $file" "Watching: $file"
        set -- "$file" "$@"
    fi
fi
exec "$python" -m twbdoc watch --open "$@"
