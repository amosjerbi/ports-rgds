# Feed the Fire (Nintendo DS)

A cosy hearth toy: a low-poly fireplace lit only by its own fire. Toss things in and
watch it roar, then die down again. A native Nintendo DS port of a three.js web page
built from a Blockbench model.

![melonDS](screens/melonds-unlock.png)

- **Top screen:** the hearth in 3D: the Blockbench fireplace, carved mantel beam,
  shield, sword and ocarina, hanging banners and clay pots, with the page's cartoon flame,
  embers, sparks and smoke puffs. The flame is the page's shader run on the CPU into a
  32x32 texture; the room is lit offline per vertex and re-coloured every frame by the
  fire's live strength.
- **Bottom screen:** the toss tray, a heat bar and a pause button. Tap a thing to toss it
  in, or drag and flick it upward to aim. The fairy gives a big boost and the bomb goes off
  with a bang. Things come back a moment after they burn.
- **Build the fire:** fill the red bar to max and a blue fairy bottle appears in the tray.
  Throw it and the fire turns blue and burns brighter, with a blue bar that drains slowly;
  keep feeding to fill it, and maxing it brings out a purple fairy, for a brighter purple
  fire. When a boost runs out the fire settles back to red. Each colour lights the room in
  its own tint. Left alone, the fire holds a few seconds and then dies down slowly. Pause
  (the button, or START) holds it while everything keeps moving.
- **Sound:** a looping fire recording (`tools/src_assets/fire_loop.mp3`, baked to 8-bit
  PCM) that swells with the fire, plus small crackles when things land.

**Play it:** copy [`feedthefire.nds`](feedthefire.nds) to your device (on the RG DS: `/storage/roms/nds/`)
or open it in melonDS / DraStic.

Controls: stylus, or D-pad to pick + A to toss. START pauses, SELECT turns the sound off and on.
Runs at 60 fps in melonDS and on the RG DS (ROCKNIX).

## Build

```
make            # build/feedthefire.nds (copy it over feedthefire.nds here to update the prebuilt ROM)
make run        # open it in melonDS
make push       # copy it to the RG DS: /storage/roms/nds/
make DEMO=1     # attract mode: tosses something every couple of seconds
```

Needs devkitARM in `/opt/devkitpro/devkitARM` and Python 3 with Pillow and numpy.
libnds 2.0, calico and ndstool are in `toolchain/`.

## Assets

`make` runs `tools/convert.py`, which turns `tools/src_assets` into `build/gen/scene_data.c`:
the Blockbench scene, the decorations, the throwables (and their tray icons, rendered
by a small software rasteriser) and the bottom-screen picture.

To add a throwable from a `.glb` model (Blender required):

```
Blender -b --python tools/import_glb.py -- tools/src_assets/thing.glb tools/src_assets/thing.json 260
```

then add one line in `convert.py` (`ITEMS['thing'] = make_glb_item('thing', size)`), put it
in `ITEM_ORDER` and `TRAY`, and give it fuel and burn time in `FUEL`.
`tools/decimate_shield.py` and `tools/fbx.py` did the same for the shield's FBX.
