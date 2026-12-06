# GBA companions on BananaOS

Every GBA companion in this repo also runs on [BananaOS](https://github.com/JorreFog/BananaLinux) (RG DS, tested on
0.5.3.4): the game in RetroArch's mGBA core on the top panel, the companion on the bottom panel, started from the
**Ports** shelf. Each companion folder has a drop-in package in its `bananaos/` subfolder:

| Companion | Package | Ports entry | Game (file name, or header code of an unzipped .gba) |
| --- | --- | --- | --- |
| Aria of Sorrow | [`aria-of-sorrow-companion/bananaos`](../aria-of-sorrow-companion/bananaos) | Aria of Sorrow Companion | `*Aria of Sorrow*`, A2CE |
| CIMA: The Enemy | [`cima-companion/bananaos`](../cima-companion/bananaos) | CIMA The Enemy Companion | `*CIMA*`, BCME |
| Circle of the Moon | [`circle-of-the-moon-companion/bananaos`](../circle-of-the-moon-companion/bananaos) | Circle of the Moon Companion | `*Circle of the Moon*`, AAME |
| Drill Dozer | [`drill-dozer-companion/bananaos`](../drill-dozer-companion/bananaos) | Drill Dozer Companion | `*Drill Dozer*`, V49E |
| Final Fantasy Tactics Advance | [`ffta-companion/bananaos`](../ffta-companion/bananaos) | Final Fantasy Tactics Advance Companion | `*Final Fantasy Tactics Advance*`, AFXE |
| Four Swords solo | [`four-swords-solo-companion/bananaos`](../four-swords-solo-companion/bananaos) | Four Swords Solo Companion | `*Four Swords Solo*` (the patched ROM) |
| Metroid Fusion | [`fusion-companion/bananaos`](../fusion-companion/bananaos) | Metroid Fusion Companion | `*Metroid Fusion*`, AMTE |
| Golden Sun | [`golden-sun-companion/bananaos`](../golden-sun-companion/bananaos) | Golden Sun Companion | `*Golden Sun (*`, AGSE |
| Golden Sun: The Lost Age | [`golden-sun-lost-age-companion/bananaos`](../golden-sun-lost-age-companion/bananaos) | Golden Sun The Lost Age Companion | `*The Lost Age*`, AGFE |
| Harmony of Dissonance | [`harmony-of-dissonance-companion/bananaos`](../harmony-of-dissonance-companion/bananaos) | Harmony of Dissonance Companion | `*Harmony of Dissonance*`, ACHE |
| Mother 3 | [`mother-3-companion/bananaos`](../mother-3-companion/bananaos) | Mother 3 Companion | `*Mother 3*`, A3UJ |
| Pokémon Emerald | [`pokemon-emerald-companion/bananaos`](../pokemon-emerald-companion/bananaos) | Pokemon Emerald Companion | `*Emerald Version*`, BPEE |
| Shining Soul II | [`shining-soul-2-companion/bananaos`](../shining-soul-2-companion/bananaos) | Shining Soul II Companion | `*Shining Soul II*`, AU2E |
| Sword of Mana | [`sword-mana-companion/bananaos`](../sword-mana-companion/bananaos) | Sword of Mana Companion | `*Sword of Mana*`, AVSE |
| Metroid: Zero Mission | [`zero-mission-companion/bananaos`](../zero-mission-companion/bananaos) | Metroid Zero Mission Companion | `*Zero Mission*`, BMXE |

Not included: the Minish Cap companion (its own native build) and the Frog companion (a Game Boy game with its own
emulator host); the netplay variants of Four Swords and Shining Soul II are ROCKNIX only.

## Install
1. Put the game in `roms/gba` on the card (or the second card's `roms/gba`, subfolders too).
2. Copy the package's contents (`<Title> Companion.sh` and its folder) into `roms/ports`: over SMB
   (`smb://<handheld's address>/banana`, Settings > Network > File sharing), or with the card in a computer. Several
   packages can sit side by side; each has its own folder. Over SSH the handheld has no SFTP server: `scp -O -r`.
3. Start **<Title> Companion** from the **Ports** shelf. F + Start quits, as in any RetroArch game.

The game uses the GBA shelf's save folder (`/data/saves/gba`), so the GBA shelf (gpSP / mGBA) and the companion share
one save. Each package logs to `roms/ports/<folder>/companion.log` (rewritten on each start).

## How it works
BananaOS has no compositor. For its own GBA shelf banana-ui lends RetroArch the top panel (a DRM lease) and keeps the
bottom one for its own panel; a program started from Ports gets both panels instead (banana-ui drops DRM master). So:

* [`launch.sh`](launch.sh) (the same in every package; `companion.conf` beside it names the game and program) finds the
  ROM, switches the bottom panel's backlight back on (run-port turns it off), and writes a small RetroArch config that
  goes on top of the card's: `network_cmd_enable` (UDP 55355, which the companions read and write the game's memory
  through), the network gamepad (UDP 55400) for the companions that press buttons, the game panel, and the shared GBA
  save folder. The card's lines for those keys are put back when RetroArch quits (also after a run cut short).
* [`panel-lease`](panel_lease.c) becomes DRM master of `/dev/dri/card0` and splits it into two DRM leases, one per
  panel (connector + CRTC + primary plane): DSI-2 top, DSI-1 bottom (`BANANA_TOP` / `BANANA_BOTTOM` override).
* RetroArch and the companion (SDL2 KMSDRM) each run with BananaOS's `/usr/lib/banana/banana-leaseshim.so` and
  `BANANA_DRM_LEASE_FD`, which turns their `open("/dev/dri/card0")` into their own lease. Touch comes from the bottom
  Goodix panel's evdev node and buttons from `retrogame_joypad`, as on ROCKNIX: the companions themselves are unchanged.

The GBA shelf and its other games are not touched.

## QA on the device
[`tools/`](tools/): `panel-shot` (`panel_shot.c`, built into `build/` by `build-all.sh`) saves what a panel shows as a PPM,
over SSH as root while anything is on screen (`panel-shot DSI-1 /tmp/bottom.ppm`). `selftest.sh` with its Ports entry
`Companion Self-Test.sh` runs every companion on the bottom panel for 6 s, each with its own leases, and keeps a
screenshot and a log of each: copy `Companion Self-Test.sh` to `roms/ports`, and `selftest.sh`, `build/panel-lease`,
`build/panel-shot` to `roms/ports/companion-selftest/`, the companions and `DejaVuSans.ttf` to its `bins/`; results in
`companion-selftest/results/`.

Tested on BananaOS 0.5.3.4 (RG DS): all 15 companions get the bottom panel, draw (their "Waiting for RetroArch" screen
without a game), open the touch panel and the pad, and quit cleanly; Circle of the Moon also end to end with its game
(connected, ROM data read, tabs switched by touch). The others share its RetroArch client code (`ra_client.c`, the same
in every companion) and RetroArch here has network commands and the network gamepad built in, but have not been played
with their games on BananaOS.

## Build
`./build-all.sh` (Docker or colima; an arm64 Debian trixie container, glibc 2.41 as BananaOS) builds `panel-lease` and
every companion, then regenerates each companion's `bananaos/` folder from [`companions.tsv`](companions.tsv). To add a
companion: a line there (tab-separated), then run it again. `DejaVuSans.ttf` comes from Debian's fonts-dejavu-core
(Bitstream Vera / DejaVu license, free to redistribute).
