#!/bin/bash
# erpsim bench start command (runs under the image's entrypoint, which links sites/assets).
# Mirrors the live bench: web on :8000 (published as 8010), plus `bench schedule` and one worker in the
# same container. It refuses to serve unless the sites volume carries the simulation sentinel.
cd /home/frappe/frappe-bench
NODE_BIN="$(ls -d /home/frappe/.nvm/versions/node/*/bin 2>/dev/null | tail -1)"
[ -n "$NODE_BIN" ] && export PATH="$NODE_BIN:$PATH"

SITE="${SITE_NAME:-sim.localhost}"
CFG="sites/$SITE/site_config.json"
if [ ! -f sites/SIMULATION_ENVIRONMENT ] || [ ! -f "$CFG" ] \
   || ! grep -q '"simulation_environment": 1' "$CFG"; then
  echo "erpsim: sites volume is not an initialised simulation volume; not serving (waiting for init)."
  exec sleep infinity
fi
case "$SITE" in frontend) echo "erpsim: refusing site name $SITE"; exec sleep infinity;; esac

# Keep sites/apps.txt to apps this image ships. Volumes created before an app was retired (dsh_bridge,
# the DSH assistant) still list it, and bench fails to import an app that is not in apps/.
if [ -f sites/apps.txt ]; then
  for a in $(cat sites/apps.txt); do [ -d "apps/$a" ] && echo "$a"; done > /tmp/erpsim-apps.txt
  cmp -s /tmp/erpsim-apps.txt sites/apps.txt || { cat /tmp/erpsim-apps.txt > sites/apps.txt; echo "apps.txt: trimmed to shipped apps"; }
fi

# Re-assert the site DB user's grant for any container IP (same self-heal as the live bench).
DU=$(sed -n 's/.*"db_user"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CFG")
DP=$(sed -n 's/.*"db_password"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CFG")
DN=$(sed -n 's/.*"db_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CFG")
if [ "$DN" = "_3b87344c91a8f6dd" ]; then echo "erpsim: refusing live db_name"; exec sleep infinity; fi
if [ -n "$DU" ] && [ -n "$DP" ]; then
  for i in $(seq 1 60); do
    if MYSQL_PWD="$DB_ROOT_PASSWORD" mariadb -h db -uroot -e "SELECT 1" >/dev/null 2>&1; then
      MYSQL_PWD="$DB_ROOT_PASSWORD" mariadb -h db -uroot -e "CREATE USER IF NOT EXISTS '$DU'@'%' IDENTIFIED BY '$DP'; ALTER USER '$DU'@'%' IDENTIFIED BY '$DP'; GRANT ALL PRIVILEGES ON \`${DN:-$DU}\`.* TO '$DU'@'%'; FLUSH PRIVILEGES;" \
        && echo "db-grant: re-asserted" || echo "db-grant: WARN could not re-assert"
      break
    fi
    sleep 2
  done
fi

setsid nohup bench schedule > /tmp/bench-schedule.log 2>&1 &
setsid nohup bench worker --queue short,default,long >> logs/worker.log 2>&1 &
exec bench serve --port 8000
