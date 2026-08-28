#!/bin/bash
# 启动 JupyterLab（与练习平台同一 uv venv 环境，自动加载同目录 .env 配置）
cd "$(dirname "$0")"

# 加载 .env（已存在的环境变量优先，不覆盖）
if [ -f .env ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in ''|\#*) continue ;; esac
    key="${line%%=*}"; val="${line#*=}"
    val="${val%\"}"; val="${val#\"}"; val="${val%\'}"; val="${val#\'}"
    if [ -n "$key" ] && [ -z "$(eval "echo \${$key+x}")" ]; then
      export "$key=$val"
    fi
  done < .env
fi

JUPYTER_HOST="${JUPYTER_HOST:-127.0.0.1}"
JUPYTER_PORT="${JUPYTER_PORT:-8601}"
JUPYTER_TOKEN="${JUPYTER_TOKEN:-trainer-exam}"

mkdir -p work/jupyter
echo "JupyterLab: http://$JUPYTER_HOST:$JUPYTER_PORT/lab?token=$JUPYTER_TOKEN"

exec .venv/bin/python -m jupyter lab \
  --ip "$JUPYTER_HOST" --port "$JUPYTER_PORT" --no-browser \
  --ServerApp.token="$JUPYTER_TOKEN" \
  --ServerApp.root_dir="$PWD/work/jupyter" \
  --ServerApp.allow_origin='*'
