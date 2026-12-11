# dev/macos のスクリプトが共通で使う関数 (source して使う。単体では実行しない)。
# macOS で Tableau Studio の検証と拡張機能の開発をするための開発用で、配布 zip には入らない。

# 表示言語: TWBDOC_LANG > LANG / LC_ALL
case "${TWBDOC_LANG:-${LC_ALL:-${LANG:-}}}" in
    ja*|JA*) TWBDOC_UI_LANG=ja ;;
    *) TWBDOC_UI_LANG=en ;;
esac
case "${TWBDOC_LANG:-}" in
    en*|EN*) TWBDOC_UI_LANG=en ;;
esac

# t "日本語" "English": 表示言語に合わせてどちらかを出す
t() {
    if [ "$TWBDOC_UI_LANG" = ja ]; then printf '%s\n' "$1"; else printf '%s\n' "$2"; fi
}

DEV_MACOS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$DEV_MACOS_DIR/../.." && pwd)"
APP_DIR="$REPO_ROOT/app"

# Python 3.10 以上の実体パスを出す (見つからなければ何も出さず 1 を返す)。
# 優先順: TWBDOC_PYTHON > リポジトリの .venv > python3.x > python3 > python
find_python() {
    local candidate executable
    for candidate in "${TWBDOC_PYTHON:-}" "$REPO_ROOT/.venv/bin/python" \
        python3.14 python3.13 python3.12 python3.11 python3.10 python3 python; do
        [ -n "$candidate" ] || continue
        command -v "$candidate" >/dev/null 2>&1 || [ -x "$candidate" ] || continue
        executable="$("$candidate" -c 'import sys; print(sys.executable) if sys.version_info >= (3, 10) else None' 2>/dev/null)" || continue
        if [ -n "$executable" ] && [ "$executable" != "None" ] && [ -x "$executable" ]; then
            printf '%s\n' "$executable"
            return 0
        fi
    done
    return 1
}

# 「マイ Tableau リポジトリ」のフォルダ (英語版 / 日本語版。どちらもなければ英語版の名前)
tableau_repository() {
    local name
    for name in "My Tableau Repository" "マイ Tableau リポジトリ"; do
        if [ -d "$HOME/Documents/$name" ]; then
            printf '%s\n' "$HOME/Documents/$name"
            return 0
        fi
    done
    printf '%s\n' "$HOME/Documents/My Tableau Repository"
}
