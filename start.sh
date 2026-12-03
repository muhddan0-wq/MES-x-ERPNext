#!/usr/bin/env bash
# MES in a box, macOS / Linux: asks for the ERPNext connection once, then builds and starts everything.
#   ./start.sh                 first start, or start again
#   ./start.sh --reconfigure   ask for the ERPNext values again
set -euo pipefail
cd "$(dirname "$0")"
RECONF=0; [ "${1:-}" = "--reconfigure" ] && RECONF=1

docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker and run this again."; exit 1; }
[ -f .env ] || cp .env.example .env

get() { sed -n "s/^$1=//p" .env | head -1; }
set_val() {
  if grep -q "^$1=" .env; then
    tmp=$(mktemp); awk -v k="$1" -v v="$2" 'BEGIN{FS=OFS="="} $1==k{print k"="v; next} {print}' .env > "$tmp" && cat "$tmp" > .env && rm -f "$tmp"
  else echo "$1=$2" >> .env; fi
}
ask() {
  local name=$1 prompt=$2 secret=${3:-} have v
  have=$(get "$name")
  [ -n "$have" ] && [ $RECONF -eq 0 ] && return
  while :; do
    if [ -n "$secret" ]; then read -r -s -p "$prompt: " v; echo; else read -r -p "$prompt${have:+ [$have]}: " v; v=${v:-$have}; fi
    case "$v" in *'$'*) echo "  The value can't contain a dollar sign; try again."; continue;; esac
    [ -n "$v" ] && { set_val "$name" "$v"; return; }
  done
}

ask ERPNEXT_URL "ERPNext address as you open it in the browser (e.g. http://localhost:8000)"
ask ERPNEXT_API_KEY "ERPNext API key"
ask ERPNEXT_API_SECRET "ERPNext API secret" secret
ask MES_ADMIN_EMAIL "MES login email (best: your ERPNext user's email)"
ask MES_ADMIN_PASSWORD "MES login password (8+ characters)" secret

# How containers reach this computer: Docker Desktop has a fixed address; Docker Engine uses the bridge gateway.
if docker info --format '{{.OperatingSystem}}' | grep -q "Docker Desktop"; then gw=192.168.65.254
else gw=$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}'); fi
set_val HOST_GATEWAY_IP "$gw"
chmod 600 .env

port=$(get MES_PORT); port=${port:-8081}
echo "Building and starting MES in a box (first start downloads AppSmith, about 2.5 GB, and takes a few minutes)..."
docker compose build setup
docker compose up -d appsmith

# Wait for the AppSmith container's own health check (docker-compose.yml) before running setup.
id=$(docker compose ps -q appsmith)
[ -n "$id" ] || { echo "The AppSmith container is not running. Check: docker compose logs appsmith"; exit 1; }
printf "Waiting for AppSmith to report healthy (1 to 3 minutes on a first start) "
start=$(date +%s); deadline=$((start + 600))
while :; do
  state=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id")
  case "$state" in
    healthy) echo " healthy after $(( $(date +%s) - start ))s"; break;;
    unhealthy|exited|dead) echo " $state"; echo "AppSmith is $state. Check: docker compose logs appsmith"; exit 1;;
  esac
  [ "$(date +%s)" -ge "$deadline" ] && { echo; echo "AppSmith did not become healthy in 10 minutes. Check: docker compose logs appsmith"; exit 1; }
  printf "."; sleep 5
done

# The setup job runs on every start: it is idempotent and picks up a changed key or URL.
docker compose up -d --force-recreate --no-deps setup >/dev/null
docker compose logs -f setup || true
code=$(docker compose ps -a setup --format '{{.ExitCode}}')
if [ "$code" != "0" ]; then
  echo; echo "Setup did not finish (see the message above). Fix .env, then run ./start.sh again."; exit 1
fi

# Final check from this computer, the way the browser reaches it, and the link to the app.
base="http://localhost:$port"
if curl -sf -m 15 "$base/api/v1/health" >/dev/null 2>&1; then health=healthy; else health="not reachable from this computer"; fi
link=$(docker compose logs --no-log-prefix setup | sed -n 's/^[[:space:]]*Open:[[:space:]]*\([^[:space:]]*\).*/\1/p' | tail -1)
link=${link:-$base}
echo
printf '%72s\n' '' | tr ' ' '='
if [ "$health" = healthy ]; then echo "MES in a box is ready"; else echo "MES in a box is set up, but this computer can't reach AppSmith yet"; fi
echo "  AppSmith:  $health ($base)"
echo "  MES app:   $link"
echo "  Sign in:   $(get MES_ADMIN_EMAIL) (password from .env)"
printf '%72s\n' '' | tr ' ' '='
