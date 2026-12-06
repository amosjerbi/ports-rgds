# Metroid Zero Mission companion on BananaOS

A drop-in Ports package of this folder's companion for [BananaOS](https://github.com/JorreFog/BananaLinux) on the RG DS:
the game in RetroArch's mGBA core on the top panel, `zm-bottom` on the bottom panel. Built by
[`bananaos/build-all.sh`](../../bananaos/); how it works: [`bananaos/README.md`](../../bananaos/README.md).

## Install
1. Put the game in `roms/gba` on the card (file name like '*Zero Mission*', or an unzipped .gba with header code BMXE).
2. Copy this folder's contents into `roms/ports` (over SMB: `smb://<handheld's address>/banana`, Settings > Network >
   File sharing; or with the card in a computer):
   ```
   roms/ports/Metroid Zero Mission Companion.sh
   roms/ports/zm-companion/
   ```
3. Start **Metroid Zero Mission Companion** from the **Ports** shelf. F + Start quits, as in any RetroArch game.

The game uses the GBA shelf's save (`/data/saves/gba`). Log: `roms/ports/zm-companion/companion.log`.
