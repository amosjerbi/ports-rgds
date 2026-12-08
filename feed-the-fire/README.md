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
- **Bottom screen:** the toss tray (16 things, plus fairy bottles you earn and an empty bottle), a heat bar and
  a pause button. Tap a thing to toss it in, or drag and flick it upward to aim. The pink
  fairy gives a big boost and the bomb goes off with a bang. Things come back a moment
  after they burn.
- **Build the fire:** fill the red bar to max and a blue fairy bottle appears in the tray.
  Throw it in and the fairy flies out, circles the fireplace and dives into the flames,
  turning them blue and brighter, with a blue bar that drains slowly; keep feeding to fill
  it, and maxing it brings out a purple fairy, for a brighter purple fire. When a boost
  runs out the fire settles back to red. Each colour lights the room in its own tint.
  Left alone, the fire holds a few seconds and then dies down slowly. Pause (the button,
  or START) holds it while everything keeps moving.
- **Escapes:** now and then the fairy slips out of a blue or purple fire, which turns red
  again, and floats around the room. An empty bottle appears in the tray: throw it into
  the fire while the fairy is loose to catch it and bring its colour back. Miss it and it
  flies away.
- **Sound:** a looping fire recording (`tools/src_assets/fire_loop.mp3`, baked to 8-bit
  PCM) that swells with the fire, plus small crackles when things land.

**Play it:** copy [`feedthefire.nds`](feedthefire.nds) to your device (on the RG DS: `/storage/roms/nds/`)
or open it in melonDS / DraStic.

Controls: stylus, or D-pad to pick + A to toss. START pauses, SELECT turns the sound off and on.
Made for 60 fps: the flame is redrawn every frame, and every other frame if a frame runs long.

## Build

```
make            # build/feedthefire.nds (copy it over feedthefire.nds here to update the prebuilt ROM)
make run        # open it in melonDS
make push       # copy it to the RG DS: /storage/roms/nds/
make DEMO=1     # attract mode: tosses something every couple of seconds
make DEMO=1 DEMO_SEL=15   # ...starting after tray spot 15 (handy to test one thing)
make DEMO=1 DEMO_SEL=15 DEMO_FAIRY=1   # ...with the blue fairy earned and quick escapes to catch
```

Needs devkitARM in `/opt/devkitpro/devkitARM`, Python 3 with Pillow and numpy, and ffmpeg
(it turns the fire recording into PCM). libnds 2.0, calico and ndstool are in `toolchain/`.

## Tuning

The fire's balance is a handful of numbers at the top of `src/main.c`: `FEED` (how much
each throw adds), `HOLD` and `DECAY` (how long the fire holds, then how fast it drains),
`BOOST_BLUE` / `BOOST_PURPLE` (how long a fairy's bar lasts with nothing fed),
`BOOST_START` / `BOOST_END` (where a fairy's bar starts and where it turns red again), and
`LOOSE_TIME` (how long an escaped fairy stays catchable) and `FIRE_SPEED` (how fast the
flame moves). How much fuel each thing gives is `FUEL` in
`tools/convert.py`.

## Assets

`make` runs `tools/convert.py`, which turns `tools/src_assets` into `build/gen/scene_data.c`:
the Blockbench scene, the decorations, the throwables (and their tray icons, rendered
by a small software rasteriser), the bottom-screen picture and the fire's sound
(`fire_loop.mp3`, crossfaded so it loops cleanly).

To add a throwable from a `.glb` or `.usdz` model (Blender required):

```
Blender -b --python tools/import_glb.py -- tools/src_assets/thing.glb tools/src_assets/thing.json 260
```

then add one line in `convert.py` (`ITEMS['thing'] = make_glb_item('thing', size)`), put it
in `ITEM_ORDER` and `TRAY`, and give it fuel and burn time in `FUEL`.
`tools/decimate_shield.py` and `tools/fbx.py` did the same for the shield's FBX.
