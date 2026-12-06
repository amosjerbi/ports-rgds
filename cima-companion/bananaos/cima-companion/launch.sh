#!/bin/bash
# BananaOS launcher shared by this repo's GBA companions (bananaos/ in the repo; a copy in each companion's folder on
# the card). The game runs in RetroArch's mGBA core on the top panel, the companion on the bottom panel. Started from
# the Ports shelf, so banana-ui hands over both panels; panel-lease splits card0 into one DRM lease per panel and
# BananaOS's banana-leaseshim.so gives each program its own.
#   launch.sh [rom]     (default: the first game in roms/gba that companion.conf's MATCH or CODES picks)
# companion.conf (beside this file):
#   TITLE   the game, for the log            BIN     the companion program in this folder
#   MATCH   a file-name pattern (shell glob)  CODES   GBA header codes (bytes 0xAC-0xAF, .gba files only)
#   REMOTE  1: also RetroArch's network gamepad (UDP 55400), for companions that press buttons
D="$(cd "$(dirname "$0")" && pwd)"
LOG="$D/companion.log"
SHIM=/usr/lib/banana/banana-leaseshim.so
. "$D/companion.conf"

if [ -z "$PANEL_STAGE" ]; then
    exec > "$LOG" 2>&1
    echo "== $(date) $TITLE, $(sed -n 's/^PRETTY_NAME=//p' /etc/os-release | tr -d '"')"
    ROM="$1"
    if [ -z "$ROM" ]; then
        # the GBA shelf's folders on this card and the second one (/run/sd2), subfolders too; macOS's ._ files skipped
        while IFS= read -r f; do
            n=${f##*/}
            case $n in ._*) continue ;; esac
            hit=0
            [ -n "$MATCH" ] && case $n in $MATCH) hit=1 ;; esac
            if [ $hit = 0 ] && [ -n "$CODES" ]; then
                case $n in *.gba|*.GBA) c=$(dd if="$f" bs=1 skip=172 count=4 2>/dev/null)
                    case " $CODES " in *" $c "*) hit=1 ;; esac ;;
                esac
            fi
            [ $hit = 1 ] && { ROM=$f; break; }
        done <<EOF
$(find /data/roms/gba /run/sd2/roms/gba -maxdepth 3 -type f \( -iname '*.gba' -o -iname '*.zip' -o -iname '*.7z' \) 2>/dev/null | sort)
EOF
    fi
    [ -f "$ROM" ] || { echo "no $TITLE ROM in roms/gba (file name like '$MATCH' or header code $CODES)"; exit 1; }
    echo "rom: $ROM"
    CORE=/usr/lib/libretro/mgba_libretro.so
    [ -f $CORE ] || CORE=/data/retroarch/cores/mgba_libretro.so
    [ -f $CORE ] || { echo "no mGBA core"; exit 1; }
    [ -x "$D/$BIN" ] || chmod +x "$D/$BIN" "$D/panel-lease" 2>/dev/null

    # RetroArch: the card's own config plus ours on top. RetroArch writes the appended keys into retroarch.cfg when
    # it quits, so the card's lines for them are kept here and put back afterwards (as run-retroarch does).
    CFG=/data/retroarch/retroarch.cfg
    [ -f $CFG ] || { mkdir -p /data/retroarch; cp /etc/banana/retroarch.cfg $CFG; }
    mkdir -p /run/companion /data/saves/gba /data/states
    KEYS='^(video_monitor_index|network_cmd_enable|network_cmd_port|network_remote_enable|network_remote_enable_user_p1|network_remote_base_port|stdin_cmd_enable|savefile_directory|sort_savefiles_enable) = '
    KEEP=/data/retroarch/.companion.keep
    if [ -f $KEEP ]; then   # a run cut short: put the card's lines back first
        sed -i -E "/$KEYS/d" $CFG && cat $KEEP >> $CFG && rm -f $KEEP && sync
    fi
    grep -E "$KEYS" $CFG > $KEEP.new; mv -f $KEEP.new $KEEP; sync
    {
        echo 'video_monitor_index = "1"'
        echo 'network_cmd_enable = "true"'
        echo 'network_cmd_port = "55355"'
        if [ "$REMOTE" = 1 ]; then
            echo 'network_remote_enable = "true"'
            echo 'network_remote_enable_user_p1 = "true"'
            echo 'network_remote_base_port = "55400"'
        fi
        echo 'stdin_cmd_enable = "false"'
        # the GBA shelf's save folder: the same save as its gpSP / mGBA
        echo 'savefile_directory = "/data/saves/gba"'
        echo 'sort_savefiles_enable = "false"'
    } > /run/companion/ra.cfg

    # run-port darkened the bottom panel: light it again (and stop bananad turning it off after a wake-up)
    BL=$(cat /run/banana/panel-off 2>/dev/null)
    [ -n "$BL" ] && [ -w "$BL/bl_power" ] && { echo 0 > "$BL/bl_power"; rm -f /run/banana/panel-off; }

    PANEL_STAGE=2 PANEL_ROM="$ROM" PANEL_CORE="$CORE" "$D/panel-lease" bash "$0"
    S=$?
    sed -i -E "/$KEYS/d" $CFG && cat $KEEP >> $CFG && rm -f $KEEP
    sync
    [ -n "$BL" ] && echo "$BL" > /run/banana/panel-off   # run-port's one_panel_restore turns it back on
    echo "== done ($S)"
    exit $S
fi

# stage 2, inside panel-lease: PANEL_LEASE_TOP / PANEL_LEASE_BOTTOM are the panels' lease fds
unset SDL_KMSDRM_FIRST
(
    eval "exec $PANEL_LEASE_TOP>&-"
    cd "$D"
    BANANA_DRM_LEASE_FD=$PANEL_LEASE_BOTTOM LD_PRELOAD=$SHIM SDL_VIDEODRIVER=kmsdrm SDL_KMSDRM_REQUIRE_DRM_MASTER=0 \
        exec "$D/$BIN"
) &
BOTTOM=$!
(
    eval "exec $PANEL_LEASE_BOTTOM>&-"
    export HOME=/data/retroarch XDG_CONFIG_HOME=/data/retroarch
    BANANA_DRM_LEASE_FD=$PANEL_LEASE_TOP LD_PRELOAD=$SHIM exec retroarch --config /data/retroarch/retroarch.cfg \
        --appendconfig /run/companion/ra.cfg -L "$PANEL_CORE" "$PANEL_ROM" < /dev/null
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
