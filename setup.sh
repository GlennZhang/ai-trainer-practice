#!/bin/bash
# 一键初始化练习平台环境（基于 requirements.txt 的 uv venv）
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "==> 创建 uv 虚拟环境..."
  uv venv .venv --python 3.12
fi

echo "==> 安装依赖（考试依赖 + 平台依赖）..."
REQ=requirements.txt
[ -f "$REQ" ] || REQ=../requirements.txt   # 兼容仓库外旧布局
uv pip install --python .venv/bin/python -r "$REQ" \
  fastapi "uvicorn[standard]" nbclient nbformat ipykernel openai python-multipart

echo "==> 注册 ipykernel（供 notebook 执行）..."
.venv/bin/python -m ipykernel install --user --name python3 --display-name "Python 3 (practice-platform)" 2>/dev/null || true

echo ""
echo "✅ 环境就绪。启动平台："
echo "   ./start.sh            # 普通启动（http://127.0.0.1:8600）"
echo "   LLM_API_KEY=xxx ./start.sh   # 启用文本题 AI 评分"
