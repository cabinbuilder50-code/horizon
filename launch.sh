#!/bin/bash
# Horizon launcher: ensure the horizon user service is running, then open the page.
PORT=8091; URL="http://127.0.0.1:$PORT/"
listening() { (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; }
listening || systemctl --user start horizon.service
for _ in $(seq 1 50); do listening && break; sleep 0.1; done
listening || { echo "horizon-server did not start: systemctl --user status horizon" >&2; exit 1; }
if command -v omarchy-launch-webapp >/dev/null 2>&1; then
  exec omarchy-launch-webapp "$URL"
fi
exec xdg-open "$URL"
