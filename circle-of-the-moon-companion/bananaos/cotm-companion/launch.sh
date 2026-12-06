#!/bin/bash
# BananaOS: Castlevania - Circle of the Moon in RetroArch (mGBA core) on the top panel, cotm-bottom on the bottom
# panel. Started from the Ports shelf ("Circle of the Moon Companion.sh"), so banana-ui hands over both panels;
# cotm-lease splits card0 into one DRM lease per panel and banana-leaseshim.so gives each program its own.
#   launch.sh [rom]     (default: the Circle of the Moon zip/gba in /data/roms/gba)
D="$(cd "$(dirname "$0")" && pwd)"
LOG="$D/cotm.log"
SHIM=/usr/lib/banana/banana-leaseshim.so

if [ -z "$COTM_STAGE" ]; then
    exec > "$LOG" 2>&1
    echo "== $(date) $(sed -n 's/^PRETTY_NAME=//p' /etc/os-release | tr -d '"')"
    ROM="$1"
    if [ -z "$ROM" ]; then
        for f in /data/roms/gba/*ircle*f*the*oon*.{zip,gba,7z} /media/*/roms/gba/*ircle*f*the*oon*.{zip,gba,7z}; do
            [ -f "$f" ] && { ROM="$f"; break; }
        done
    fi
    [ -f "$ROM" ] || { echo "no Circle of the Moon ROM in /data/roms/gba"; exit 1; }
    echo "rom: $ROM"
    CORE=/usr/lib/libretro/mgba_libretro.so
    [ -f /data/retroarch/cores/mgba_libretro.so ] && [ ! -f $CORE ] && CORE=/data/retroarch/cores/mgba_libretro.so
    [ -f $CORE ] || { echo "no mGBA core"; exit 1; }

    # RetroArch: its own config on the card plus ours on top. RetroArch writes the appended keys into retroarch.cfg
    # when it quits, so the card's lines for them are kept here and put back afterwards (as run-retroarch does).
    CFG=/data/retroarch/retroarch.cfg
    [ -f $CFG ] || { mkdir -p /data/retroarch; cp /etc/banana/retroarch.cfg $CFG; }
    mkdir -p /run/cotm /data/saves/gba /data/states
    KEYS='^(video_monitor_index|network_cmd_enable|network_cmd_port|stdin_cmd_enable|savefile_directory|sort_savefiles_enable) = '
    KEEP=/data/retroarch/.cotm-companion.keep
    if [ -f $KEEP ]; then   # a run cut short: put the card's lines back first
        sed -i -E "/$KEYS/d" $CFG && cat $KEEP >> $CFG && rm -f $KEEP && sync
    fi
    grep -E "$KEYS" $CFG > $KEEP.new; mv -f $KEEP.new $KEEP; sync
    cat > /run/cotm/ra.cfg <<EOF
video_monitor_index = "1"
network_cmd_enable = "true"
network_cmd_port = "55355"
stdin_cmd_enable = "false"
savefile_directory = "/data/saves/gba"
sort_savefiles_enable = "false"
EOF

    # run-port darkened the bottom panel: light it again (and stop bananad turning it off after a wake-up)
    BL=$(cat /run/banana/panel-off 2>/dev/null)
    [ -n "$BL" ] && [ -w "$BL/bl_power" ] && { echo 0 > "$BL/bl_power"; rm -f /run/banana/panel-off; }

    COTM_STAGE=2 COTM_ROM="$ROM" COTM_CORE="$CORE" "$D/cotm-lease" bash "$0"
    S=$?
    sed -i -E "/$KEYS/d" $CFG && cat $KEEP >> $CFG && rm -f $KEEP
    sync
    [ -n "$BL" ] && echo "$BL" > /run/banana/panel-off   # run-port's one_panel_restore turns it back on
    echo "== done ($S)"
    exit $S
fi

# stage 2, inside cotm-lease: COTM_LEASE_TOP / COTM_LEASE_BOTTOM are this panel's lease fds
unset SDL_KMSDRM_FIRST
(
    eval "exec $COTM_LEASE_TOP>&-"
    cd "$D"
    BANANA_DRM_LEASE_FD=$COTM_LEASE_BOTTOM LD_PRELOAD=$SHIM SDL_VIDEODRIVER=kmsdrm SDL_KMSDRM_REQUIRE_DRM_MASTER=0 \
        exec "$D/cotm-bottom"
) &
BOTTOM=$!
(
    eval "exec $COTM_LEASE_BOTTOM>&-"
    export HOME=/data/retroarch XDG_CONFIG_HOME=/data/retroarch
    BANANA_DRM_LEASE_FD=$COTM_LEASE_TOP LD_PRELOAD=$SHIM exec retroarch --config /data/retroarch/retroarch.cfg \
        --appendconfig /run/cotm/ra.cfg -L "$COTM_CORE" "$COTM_ROM" < /dev/null
) &
RA=$!
trap 'kill -TERM $RA $BOTTOM 2>/dev/null' TERM INT HUP
wait $RA; S=$?
while kill -0 $RA 2>/dev/null; do wait $RA; S=$?; done
echo "retroarch exited ($S)"
kill -TERM $BOTTOM 2>/dev/null
for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 $BOTTOM 2>/dev/null || break; sleep 0.2; done
kill -KILL $BOTTOM 2>/dev/null
exit $S
