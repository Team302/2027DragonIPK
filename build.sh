#!/bin/bash
# Builds <Package>_<Version>.ipk from control/ + overlay/ (same layout as Limelight's examples)
set -euo pipefail
# ./build.sh <dir> builds one package folder; ./build.sh (or "all") builds every folder with
# control/control and keeps going past failures
if [ "${1:-all}" = all ]; then
  cd "$(dirname "$0")"
  failed=()
  for d in */; do
    d=${d%/}
    [ -f "$d/control/control" ] || continue
    bash "$0" "$d" || failed+=("$d")
  done
  [ ${#failed[@]} -eq 0 ] || { echo "FAILED: ${failed[*]}" >&2; exit 1; }
  exit 0
fi
cd "$(dirname "$0")/$1"
[ -f control/control ] || { echo "no control/control in $1" >&2; exit 1; }
[ -d overlay ] || { echo "no overlay/ in $1 (not committed?)" >&2; exit 1; }
NAME=$(awk -F': *' '/^Package:/{print $2}' control/control)
VER=$(awk -F': *' '/^Version:/{print $2}' control/control)
OUT="${NAME}_${VER}.ipk"
B=$(mktemp -d); trap 'rm -rf "$B"' EXIT
# Stage a copy with explicit modes: a checkout on /mnt/c (WSL) or NTFS reports everything as
# 0777, which would install world-writable files and dirs (even /etc) on the robot.
mkdir "$B/s" && cp -r control overlay "$B/s/"
find "$B/s" \( -name __pycache__ -o -name networktables.json \) -prune -exec rm -rf {} +
find "$B/s" -type d -exec chmod 755 {} + && find "$B/s" -type f -exec chmod 644 {} +
chmod 755 "$B"/s/control/{postinst,prerm,postrm}
find "$B/s/overlay" -path '*/usr/local/bin/*' -type f \( -name '*.py' -o -name '*.sh' \) -exec chmod 755 {} +
find "$B/s/overlay" -path '*/systemd/system-generators/*' -type f -exec chmod 755 {} +
# --owner/--group 0 so files land root-owned on the device, not as your build UID
TAROPTS=(--owner=0 --group=0 --numeric-owner --sort=name)
tar "${TAROPTS[@]}" -czf "$B/control.tar.gz" -C "$B/s/control" .
tar "${TAROPTS[@]}" -czf "$B/data.tar.gz"    -C "$B/s/overlay" .
rm -f "$OUT"
( cd "$B" && ar r "$OLDPWD/$OUT" control.tar.gz data.tar.gz ) 2>/dev/null
echo "built $OUT"
