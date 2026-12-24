#!/usr/bin/env bash
# 财经微头条工作台 - 启动脚本
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d ".venv" ] || ! .venv/bin/python -c "import streamlit" >/dev/null 2>&1; then
  echo "未检测到完整运行环境，先执行安装..."
  ./setup.sh
fi

# shellcheck disable=SC1091
source .venv/bin/activate
mkdir -p data

PORT="${FMH_PORT:-8501}"
echo "启动财经微头条工作台：http://localhost:${PORT}"
exec streamlit run app.py --server.port "$PORT" "$@"
