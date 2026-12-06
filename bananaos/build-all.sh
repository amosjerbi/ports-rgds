#!/usr/bin/env bash
# Builds every GBA companion and panel-lease (arm64 Debian trixie container: Docker or colima) and fills each
# companion's bananaos/ folder with a drop-in Ports package for BananaOS (companions.tsv lists them).
#   bananaos/build-all.sh
set -euo pipefail
B="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
R="$(dirname "$B")"
docker build -q --platform linux/arm64 -t rgds-bananaos-build "$B" >/dev/null
docker run --rm --platform linux/arm64 -v "$R":/repo -w /repo rgds-bananaos-build bash -euc '
    mkdir -p bananaos/build
    cc -std=gnu11 -O2 -Wall $(pkg-config --cflags libdrm) bananaos/panel_lease.c -o bananaos/build/panel-lease -ldrm
    cc -std=gnu11 -O2 -Wall $(pkg-config --cflags libdrm) bananaos/tools/panel_shot.c -o bananaos/build/panel-shot -ldrm
    cp /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf bananaos/build/
    grep -v "^#" bananaos/companions.tsv | cut -f1 | while read -r d; do make -s -C "$d"; done'
grep -v '^#' "$B/companions.tsv" | while IFS=$'\t' read -r repo dir bin title match codes remote note; do
    [ "$codes" = - ] && codes=
    out="$R/$repo/bananaos"
    rm -rf "$out"; mkdir -p "$out/$dir"
    cp "$R/$repo/build/$bin" "$B/build/panel-lease" "$B/build/DejaVuSans.ttf" "$B/launch.sh" "$out/$dir/"
    printf 'TITLE=%q\nBIN=%q\nMATCH=%q\nCODES=%q\nREMOTE=%q\n' "$title" "$bin" "$match" "$codes" "$remote" > "$out/$dir/companion.conf"
    cat > "$out/$title Companion.sh" <<SH
#!/bin/bash
# Ports entry (BananaOS): $title on the top panel, its touch companion on the bottom one. See README.md.
# Run with bash, so it works even if the files lost their permissions on the way over SMB.
D="\$(cd "\$(dirname "\$0")" && pwd)"
exec bash "\$D/$dir/launch.sh" "\$@"
SH
    chmod +x "$out/$title Companion.sh" "$out/$dir/launch.sh" "$out/$dir/$bin" "$out/$dir/panel-lease"
    rom="file name like '$match'"; [ -n "$codes" ] && rom="$rom, or an unzipped .gba with header code $codes"
    cat > "$out/README.md" <<MD
# $title companion on BananaOS

A drop-in Ports package of this folder's companion for [BananaOS](https://github.com/JorreFog/BananaLinux) on the RG DS:
the game in RetroArch's mGBA core on the top panel, \`$bin\` on the bottom panel. Built by
[\`bananaos/build-all.sh\`](../../bananaos/); how it works: [\`bananaos/README.md\`](../../bananaos/README.md).

## Install
1. Put the game in \`roms/gba\` on the card ($rom).${note:+ $note}
2. Copy this folder's contents into \`roms/ports\` (over SMB: \`smb://<handheld's address>/banana\`, Settings > Network >
   File sharing; or with the card in a computer):
   \`\`\`
   roms/ports/$title Companion.sh
   roms/ports/$dir/
   \`\`\`
3. Start **$title Companion** from the **Ports** shelf. F + Start quits, as in any RetroArch game.

The game uses the GBA shelf's save (\`/data/saves/gba\`). Log: \`roms/ports/$dir/companion.log\`.
MD
    echo "packaged $repo/bananaos ($dir, $bin)"
done
