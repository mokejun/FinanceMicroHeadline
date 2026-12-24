#!/usr/bin/env bash
# 财经微头条工作台 - 首次安装脚本
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "未找到 $PYTHON_BIN，请先安装 Python 3.10 及以上版本。" >&2
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "创建虚拟环境 .venv ..."
  "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
python -m pip install -r requirements.txt

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "已生成 .env（默认配置，可按需编辑，已被 .gitignore 忽略）。"
fi

mkdir -p data
echo "安装完成。运行 ./start.sh 启动工作台。"
