#!/bin/sh
# Run on the deployment host behind a TLS reverse proxy. Search needs
# logged-in cookies. Optional agent keys live outside the regenerated .env.
# WARNING: running ./deploy.sh without LLM_PROVIDER switches an existing
# DeepSeek deployment to Qwen. Set LLM_PROVIDER=deepseek to keep DeepSeek.
set -e
cd /opt/ebsearch
VS=/opt/videosummary/.env
VS_API_KEY=$(grep '^VS_API_KEY=' "$VS" | cut -d= -f2- | tr -d '\r"')
# Text LLM provider for synthesis, rerank, query expansion and classification:
#   LLM_PROVIDER=qwen      (default) Set QWEN_ENV_FILE to a private env file
#                          containing DASHSCOPE_API_KEY=<key>. QWEN_MODEL and
#                          QWEN_BASE_URL (official DashScope only) are optional.
#   LLM_PROVIDER=deepseek  roll back to DeepSeek (deepseek-v4-pro synthesis), using
#                          the DeepSeek VS_LLM_* settings kept in $VS.
# To route synthesis to Groq gpt-oss-120b via the relay instead, add
# EBS_SYNTH_BASE_URL=https://api.groq.com/openai/v1 + EBS_SYNTH_API_KEY +
# EBS_SYNTH_PROXY to the .env below.
LLM_PROVIDER=${LLM_PROVIDER:-qwen}
case "$LLM_PROVIDER" in
  qwen)
    LLM_BASE=${QWEN_BASE_URL:-https://dashscope.aliyuncs.com/compatible-mode/v1}
    SYNTH_MODEL=${QWEN_MODEL:-qwen3.7-flash}
    RERANK_MODEL=$SYNTH_MODEL
    # The Bailian key may only ever be sent to official Aliyun DashScope hosts.
    case "$LLM_BASE" in
      https://dashscope.aliyuncs.com/compatible-mode/v1|https://dashscope-intl.aliyuncs.com/compatible-mode/v1|https://dashscope-us.aliyuncs.com/compatible-mode/v1) ;;
      *) echo "refusing QWEN_BASE_URL=$LLM_BASE (not an official DashScope endpoint)" >&2; exit 1 ;;
    esac
    QWEN_ENV_FILE=${QWEN_ENV_FILE:-/opt/qwen/qwen.env}
    if ! [ -r "$QWEN_ENV_FILE" ]; then
      echo "cannot read QWEN_ENV_FILE — provide it, or run LLM_PROVIDER=deepseek $0" >&2
      exit 1
    fi
    # Read literal assignments only. Skip empty placeholders, but never fall
    # back to an older key if the final nonempty assignment is malformed.
    if ! LLM_KEY=$(awk '
      sub(/^[[:space:]]*(export[[:space:]]+)?DASHSCOPE_API_KEY[[:space:]]*=[[:space:]]*/, "") {
        sub(/\r$/, "")
        if (match($0, /^"[^"]*"|^\047[^\047]*\047/)) {
          tail = substr($0, RLENGTH + 1)
          value = substr($0, 2, RLENGTH - 2)
          if (tail !~ /^[[:space:]]*(#.*)?$/) { key = ""; next }
        } else {
          sub(/#.*/, "")
          sub(/[[:space:]]+$/, "")
          value = $0
          if (value ~ /["\047]/) { key = ""; next }
        }
        if (value != "") key = value
      }
      END {
        if (key == "" || key ~ /[[:space:]]/) exit 1
        print key
      }
    ' < "$QWEN_ENV_FILE"); then
      echo "missing or invalid DASHSCOPE_API_KEY in QWEN_ENV_FILE" >&2; exit 1
    fi
    ;;
  deepseek)
    # Read the original DeepSeek settings for rollback.
    LLM_KEY=$(grep '^VS_LLM_API_KEY=' "$VS" | cut -d= -f2- | tr -d '\r"')
    LLM_BASE=$(grep '^VS_LLM_BASE_URL=' "$VS" | cut -d= -f2- | tr -d '\r"')
    [ -z "$LLM_BASE" ] && LLM_BASE=https://api.deepseek.com
    SYNTH_MODEL=deepseek-v4-pro
    RERANK_MODEL=deepseek-v4-flash
    ;;
  *) echo "unknown LLM_PROVIDER=$LLM_PROVIDER (qwen|deepseek)" >&2; exit 1 ;;
esac
# Guardrail envs (optional; defaults apply when absent — add to the .env below to override):
#   EBS_USER_REPORTS_PER_HOUR=6   per-user /api/research cap (sliding hour); 0 = off
# Creator opt-out lives on the AIVideoSummary side: set VS_BLOCKLIST_FILE in
# the backend environment (one BV id or
# uploader name per line); blocked videos return 451 and the fan-out skips them.
# reuse an existing gate key if present, else mint one
if [ -f /opt/ebsearch/.env ] && grep -q '^EBS_SERVER_API_KEY=' /opt/ebsearch/.env; then
  EBS_KEY=$(grep '^EBS_SERVER_API_KEY=' /opt/ebsearch/.env | cut -d= -f2-)
else
  EBS_KEY=ebs_$(openssl rand -hex 16 2>/dev/null || (head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n'))
fi
(umask 077; cat > /opt/ebsearch/.env.tmp <<EOF
EBS_BACKEND_URL=http://127.0.0.1:8010
EBS_BACKEND_API_KEY=$VS_API_KEY
EBS_LLM_API_KEY=$LLM_KEY
EBS_LLM_BASE_URL=$LLM_BASE
EBS_SYNTH_MODEL=$SYNTH_MODEL
EBS_RERANK_MODEL=$RERANK_MODEL
EBS_COOKIES_FILE=/app/cookies.txt
EBS_SERVER_API_KEY=$EBS_KEY
EBS_HOST=127.0.0.1
EBS_PORT=8020
EBS_MAX_VIDEOS=4
EBS_MIN_PLAY=1000
EOF
)
chmod 600 /opt/ebsearch/.env.tmp
mv /opt/ebsearch/.env.tmp /opt/ebsearch/.env
unset LLM_KEY
echo "=== build ==="
# Set PIP_INDEX_URL (e.g. https://mirrors.aliyun.com/pypi/simple/) when
# building on hosts with a slow connection to the official index.
docker build -q -t ebsearch:latest \
  ${PIP_INDEX_URL:+--build-arg PIP_INDEX_URL=$PIP_INDEX_URL} \
  /opt/ebsearch
AGENT_ENV=
[ -f /opt/agent/agent.env ] && AGENT_ENV="--env-file /opt/agent/agent.env"
docker rm -f ebsearch 2>/dev/null || true
mkdir -p /opt/ebsearch/data
docker run -d --name ebsearch --restart unless-stopped --network host -m 300m \
  --env-file /opt/ebsearch/.env \
  --env-file /opt/auth/auth.env \
  $AGENT_ENV \
  -v /opt/videosummary/cookies.txt:/app/cookies.txt:ro \
  -v /opt/ebsearch/data:/app/data \
  -v /opt/auth:/app/db \
  ebsearch:latest >/dev/null
sleep 5
echo "=== container ==="; docker ps --filter name=ebsearch --format '{{.Names}} {{.Status}}'
echo "=== health ==="; curl -s -m 8 http://127.0.0.1:8020/health; echo
curl -s -m 8 -o /dev/null -w 'GET / HTTP=%{http_code}\n' http://127.0.0.1:8020/
curl -s -m 8 -o /dev/null -w 'POST /api/research (no key, expect 401) HTTP=%{http_code}\n' \
  -X POST http://127.0.0.1:8020/api/research -H 'Content-Type: application/json' -d '{"topic":"x"}'
echo "=== text LLM ==="
# A pipeline would hide a failed docker exec if it produced partial output.
ENV_OUT=$(docker exec ebsearch env)
missing_llm_env=0
for name in EBS_LLM_BASE_URL EBS_SYNTH_MODEL EBS_RERANK_MODEL; do
  if ! printf '%s\n' "$ENV_OUT" | grep -E "^${name}=.*[^[:space:]]"; then
    echo "container environment missing or empty: $name" >&2
    missing_llm_env=1
  fi
done
unset ENV_OUT
[ "$missing_llm_env" -eq 0 ] || exit 1
# The gate key is never printed; read it on the server from the generated .env.
echo "EBS_SERVER_API_KEY: $( [ -n "$EBS_KEY" ] && echo set || echo MISSING ) (see generated .env)"
