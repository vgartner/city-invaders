# Licensing

City Invaders is free software and has to stay open.

| Part | Licence |
|---|---|
| Source code: `godot/scripts/`, `tools/`, project files | **GNU GPL v3** ([LICENSE](../LICENSE)): anyone may use, change and share it; changed versions that are distributed must stay GPL with their source |
| Models, textures, sounds and videos made for the project (`godot/assets/`, `tools/blender/` output, `maps/*/user/`) | **CC BY-SA 4.0** unless `godot/assets/CREDITS.md` says otherwise |
| Generated maps (`godot/city/*`, in the repository through Git LFS) | **CC BY-SA 4.0** with "© OpenStreetMap contributors (ODbL)": they contain OSM data and CC BY-SA facade photos |
| Third-party material | its own licence, listed in [`godot/assets/CREDITS.md`](../godot/assets/CREDITS.md) |

## Data sources

| Source | Licence | Attribution |
|---|---|---|
| OpenStreetMap | ODbL | © OpenStreetMap contributors |
| Mapillary photos and facade textures made from them | CC BY-SA 4.0 | © Mapillary contributors |
| Wikimedia Commons photos | per file (mostly CC BY-SA) | `maps/*/facades/commons_credits.txt` |
| Copernicus GLO-30 DEM | Copernicus DEM licence | in CREDITS.md |
| Maxar Open Data Program satellite image (Porto Alegre, 2 February 2024, through OpenAerialMap) and the roofs read from it (`maps/*/data/*_roofs.json`) | CC BY-NC 4.0 | Maxar Open Data Program; in CREDITS.md |
| Poly Haven, ambientCG, Kenney, MakeHuman | CC0 | none required |

The satellite image is only read (`tools/map/roofs.py`: is a roof tiles, a
slab or sheet metal, and what colour) - it is not in the repository and no
pixel of it is in the game. Its licence is non-commercial, and so is the
roofs file made from it: whoever distributes the maps commercially leaves
`*_roofs.json` out and rebuilds them (the roofs then fall back to tiles on
low buildings and slabs on the rest).

Google Maps and Street View imagery is not allowed: Google's terms forbid
copying it into other products.

## Brands and trademarks

The game is set in Rio Grande do Sul, and local brands are part of that
landscape: Farmácias São João, Charrua, Fruki, the colours of Grêmio and
Internacional, and others. They appear because they belong to the region's
everyday life and culture.

- All trademarks, logos and brand names are the property of their respective
  owners. Their appearance does not imply any affiliation with or endorsement
  by them.
- They are not covered by the project's licences: the GPL and CC BY-SA apply
  to our code and our own artwork, not to third-party marks.
- Prefer brand material the owner has published or that is in the public
  domain (e.g. text logos on Wikimedia Commons), and note its source in
  CREDITS.md.
- If a brand owner asks for their mark to be removed, it will be removed.
