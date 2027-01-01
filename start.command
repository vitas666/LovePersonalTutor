#!/bin/bash
# 雙擊即可開始。也可以加指令，例如：./start.command report "小美"
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ] || ! cmp -s line_export/requirements.txt .venv/installed.txt; then
  echo "正在準備執行環境…"
  python3 -m venv .venv &&
    .venv/bin/python -m pip install -q --disable-pip-version-check -r line_export/requirements.txt &&
    cp line_export/requirements.txt .venv/installed.txt || { echo "準備失敗，請檢查網路。"; exit 1; }
fi
if [ "$1" = web ]; then
  shift
  exec .venv/bin/python line_export/web.py "$@"
fi
exec .venv/bin/python line_export/line_tool.py "$@"
