#!/bin/bash
# 启动练习平台（自动加载同目录 .env 配置）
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

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8600}"
echo "练习平台: http://$HOST:$PORT  (AI评分: $([ -n "$LLM_API_KEY" ] && echo 已启用/$LLM_MODEL || echo 未配置))"

exec .venv/bin/python -m uvicorn server.app:app --host "$HOST" --port "$PORT" "$@"
