# Circle of the Moon companion on BananaOS

The same `cotm-bottom` companion as in the parent folder, packaged for [BananaOS](https://github.com/JorreFog/BananaLinux)
on the RG DS (tested on BananaOS 0.5.3.4). Castlevania: Circle of the Moon runs in RetroArch's mGBA core on the top
panel and the touch companion (DSS / EQUIP / ITEM / MAGIC / MAP) on the bottom panel.

## Install
1. Put `Castlevania - Circle of the Moon (USA).zip` (or `.gba`) in `roms/gba` on the card.
2. Copy this folder's contents into `roms/ports` on the card: over SMB (`smb://<handheld's address>/banana`,
   Settings > Network > File sharing), or with the card in a computer:
   ```
   roms/ports/Circle of the Moon Companion.sh
   roms/ports/cotm-companion/launch.sh
   roms/ports/cotm-companion/cotm-bottom
   roms/ports/cotm-companion/cotm-lease
   roms/ports/cotm-companion/DejaVuSans.ttf
   ```
3. Start **Circle of the Moon Companion** from the **Ports** shelf. Quit with F + Start as for any RetroArch game.

Over SSH, the handheld has no SFTP server, so use `scp -O`:
```sh
scp -O -r "Circle of the Moon Companion.sh" cotm-companion root@<address>:/data/roms/ports/
```

## How it works
BananaOS has no compositor, and for its own GBA shelf banana-ui keeps the bottom panel for itself (it lends RetroArch
only the top one). A game started from Ports gets both panels instead, so the companion runs from there:

* `launch.sh` finds the ROM in `/data/roms/gba`, switches the bottom panel's backlight back on (run-port turns it off),
  and adds a small config on top of the card's RetroArch config: `network_cmd_enable` (UDP 55355, which the companion
  reads and writes the game's memory through), the game panel, and the shared GBA save folder `/data/saves/gba`, so the
  same save as the GBA shelf's gpSP / mGBA is used. Those keys' original lines are put back when RetroArch quits.
* `cotm-lease` (`../src/cotm_lease.c`) becomes DRM master of `/dev/dri/card0` and splits it into two DRM leases, one
  per panel (connector + CRTC + primary plane): DSI-2 top, DSI-1 bottom.
* RetroArch and `cotm-bottom` (SDL2 KMSDRM) each run with BananaOS's `/usr/lib/banana/banana-leaseshim.so` and
  `BANANA_DRM_LEASE_FD`, which turns their `open("/dev/dri/card0")` into their own lease. Touch is read from the bottom
  Goodix panel's evdev node, SELECT from `retrogame_joypad`.

The GBA shelf and its other games are unchanged. Log: `roms/ports/cotm-companion/cotm.log` (rewritten on each start).

## Build
From the parent folder: `./build.sh` (arm64 Debian trixie container, same glibc 2.41 as BananaOS) builds
`build/cotm-bottom` and `build/cotm-lease`; copy them into `cotm-companion/` here.

`DejaVuSans.ttf` is from the DejaVu fonts (Bitstream Vera / DejaVu license, free to redistribute).
