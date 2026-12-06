# Golden Sun companion on BananaOS

A drop-in Ports package of this folder's companion for [BananaOS](https://github.com/JorreFog/BananaLinux) on the RG DS:
the game in RetroArch's mGBA core on the top panel, `gs-bottom` on the bottom panel. Built by
[`bananaos/build-all.sh`](../../bananaos/); how it works: [`bananaos/README.md`](../../bananaos/README.md).

## Install
1. Put the game in `roms/gba` on the card (file name like '*Golden Sun (*', or an unzipped .gba with header code AGSE).
2. Copy this folder's contents into `roms/ports` (over SMB: `smb://<handheld's address>/banana`, Settings > Network >
   File sharing; or with the card in a computer):
   ```
   roms/ports/Golden Sun Companion.sh
   roms/ports/gs-companion/
   ```
3. Start **Golden Sun Companion** from the **Ports** shelf. F + Start quits, as in any RetroArch game.

The game uses the GBA shelf's save (`/data/saves/gba`). Log: `roms/ports/gs-companion/companion.log`.
