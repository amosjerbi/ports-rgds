#!/bin/bash
# QA (BananaOS): every companion on the bottom panel for a few seconds each, without a game, each with its own pair of
# DRM leases (panel-lease, as launch.sh starts them); a screenshot (panel-shot) and the log of each in results/.
# Shows that each one gets its panel, its font, the touch panel and the pad, and keeps running. From the Ports shelf:
#   roms/ports/Companion Self-Test.sh -> roms/ports/companion-selftest/selftest.sh   (bins/ holds the companions)
D="$(cd "$(dirname "$0")" && pwd)"
SHIM=/usr/lib/banana/banana-leaseshim.so
if [ -z "$PANEL_STAGE" ]; then
    mkdir -p "$D/results"; rm -f "$D/results/"*
    exec > "$D/results/selftest.log" 2>&1
    echo "== $(date)"
    BL=$(cat /run/banana/panel-off 2>/dev/null)
    [ -n "$BL" ] && [ -w "$BL/bl_power" ] && { echo 0 > "$BL/bl_power"; rm -f /run/banana/panel-off; }
    for b in $(ls "$D"/bins/*-bottom | sort -r); do
        echo "-- ${b##*/}"
        PANEL_STAGE=2 PANEL_BIN=$b "$D/panel-lease" bash "$0" 2>&1 | grep -v '^panel-lease: DSI' | sed 's/^/   /'
    done
    [ -n "$BL" ] && echo "$BL" > /run/banana/panel-off
    echo "== done"; exit 0
fi
unset SDL_KMSDRM_FIRST
eval "exec $PANEL_LEASE_TOP>&-"
n=${PANEL_BIN##*/}
( cd "$D/bins"; BANANA_DRM_LEASE_FD=$PANEL_LEASE_BOTTOM LD_PRELOAD=$SHIM SDL_VIDEODRIVER=kmsdrm \
    SDL_KMSDRM_REQUIRE_DRM_MASTER=0 exec "$PANEL_BIN" ) > "$D/results/$n.log" 2>&1 &
P=$!
sleep 6
if kill -0 $P 2>/dev/null; then echo "running after 6 s"; else wait $P; echo "EXITED ($?)"; fi
"$D/panel-shot" DSI-1 "$D/results/$n.ppm" >/dev/null 2>&1 || echo "no screenshot"
kill -TERM $P 2>/dev/null
for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 $P 2>/dev/null || break; sleep 0.2; done
kill -0 $P 2>/dev/null && { echo "did not quit on TERM"; kill -KILL $P; }
wait $P 2>/dev/null; echo "exit status $?"
