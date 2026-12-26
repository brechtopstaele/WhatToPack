#!/usr/bin/env bash
# Installs WhatToPack on Debian or Ubuntu, or updates it. Run as root; running it again is safe.
set -euo pipefail

APP=/opt/whattopack
DATA=/var/lib/whattopack
CONFIG=/etc/whattopack.env

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this as root." >&2
  exit 1
fi
if [ "$(cd "$(dirname "$0")/.." && pwd)" != "$APP" ]; then
  echo "WhatToPack has to be in $APP." >&2
  exit 1
fi

# Get the newest version first, then continue with the newest version of this script.
if [ "${1:-}" != "--no-pull" ]; then
  git -C "$APP" pull --ff-only
  exec bash "$APP/deploy/install.sh" --no-pull
fi

as_app() {
  runuser -u whattopack -- env WHATTOPACK_DATA="$DATA" "$@"
}

echo "== Installing what the app needs"
if ! dpkg -s python3-venv curl >/dev/null 2>&1; then
  apt-get update -q
  apt-get install -yq python3-venv curl
fi
[ -x "$APP/.venv/bin/pip" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --disable-pip-version-check -r "$APP/requirements.txt"
"$APP/.venv/bin/python" -m compileall -q "$APP/app.py" "$APP/whattopack" "$APP/migrations"

id whattopack >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin whattopack
install -d -o whattopack -g whattopack -m 700 "$DATA" "$DATA/before-update"
if [ ! -f "$CONFIG" ]; then
  cat > "$CONFIG" <<CONFIG
WHATTOPACK_DATA=$DATA
# Tailscale takes care of HTTPS
BEHIND_HTTPS=1
HOME_COUNTRY=BE
CONFIG
fi

echo "== Updating the database"
systemctl stop whattopack 2>/dev/null || true
trap 'systemctl start whattopack 2>/dev/null || true' EXIT
if [ -f "$DATA/packpal.sqlite" ]; then
  as_app cp "$DATA/packpal.sqlite" "$DATA/before-update/packpal-$(date +%Y%m%d-%H%M%S).sqlite"
  # Keep the five newest copies
  find "$DATA/before-update" -name 'packpal-*.sqlite' | sort -r | tail -n +6 | xargs -r rm --
fi
cd "$APP"
as_app "$APP/.venv/bin/flask" --app app db upgrade

echo "== Starting"
install -m 644 "$APP/deploy/whattopack.service" /etc/systemd/system/whattopack.service
systemctl daemon-reload
systemctl enable -q whattopack
trap - EXIT
systemctl start whattopack

for _ in $(seq 20); do
  if curl -fsS -o /dev/null http://127.0.0.1:8000/login 2>/dev/null; then
    echo "WhatToPack is running."
    exit 0
  fi
  sleep 0.5
done
echo "WhatToPack did not start. Look at: journalctl -u whattopack -n 50" >&2
exit 1
