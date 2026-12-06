#!/bin/sh
set -eu
project=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
bundled_python="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
check_python() {
    command -v "$1" >/dev/null 2>&1 && "$1" -c 'import sys; assert sys.version_info >= (3, 10); import reportlab' >/dev/null 2>&1
}
if [ -n "${MVP_PYTHON:-}" ]; then
    python="$MVP_PYTHON"
elif check_python "$project/.venv/bin/python"; then
    python="$project/.venv/bin/python"
elif check_python python3; then
    python=python3
elif check_python "$bundled_python"; then
    python="$bundled_python"
else
    printf '%s\n' 'Нужны Python 3.10+ и ReportLab. Инструкция установки находится в README.md.' >&2
    exit 2
fi
exec "$python" -B "$project/app/main.py" "$@"
