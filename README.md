# Night Shift Operator — Retro-Futuristic Mission Patch

A program that draws one original mission patch for an autonomous
night-shift AI operator: a cream-helmeted robot operator with glowing cyan
lenses, an amber crescent moon, a tilted orbital ring with a small
satellite, retro horizon stripes, and arc lettering
("NIGHT SHIFT OPERATOR" / "AUTONOMOUS UNIT" / "EST. 2087") on a stitched
cream patch ring — bold flat colour, high contrast, readable at
sleeve-patch size.

## How it works

`main.py` is pure Python standard library (no PIL/numpy). The scene is
rasterised from flat-colour shapes (circles, polygons, rings, a hand-built
block-letter font) into a palette-indexed buffer at 2x supersampling,
box-downsampled to 1024x1024 for clean anti-aliased edges, and encoded as
PNG with `zlib` + `struct`. Runs in about a second.

## Run

```sh
python3 main.py            # writes /output/entry.png (1024x1024)
ENTRY_PNG=./entry.png python3 main.py   # override output path for testing
```

Output: one 1024x1024 PNG, well under 1 MiB.

MIT licensed — see `LICENSE`.
