#!/bin/sh
set -eu
mkdir -p /data/profile /data/workspace
# Chromium locks its profile with a symlink naming "<hostname>-<pid>". The
# profile lives on the /data volume, so a recreated container (new hostname,
# reused PIDs) would see a stale lock and refuse to start. Only this script
# launches Chromium on this volume and supervisord never runs two, so a lock
# here is always left over from a previous container or crash.
for lock in SingletonLock SingletonSocket SingletonCookie; do
  if [ -L "/data/profile/$lock" ] || [ -e "/data/profile/$lock" ]; then
    rm -f "/data/profile/$lock"
  fi
done
exec chromium --no-sandbox --disable-dev-shm-usage --no-first-run \
  --disable-session-crashed-bubble --disable-infobars \
  --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 \
  --user-data-dir=/data/profile --window-size=1280,760 --window-position=0,0 \
  about:blank
