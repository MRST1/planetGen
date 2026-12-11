# Procedural Planet Generator + Interactive 3D Gallery

A Blender/Python project for generating low-poly, triangle-based procedural worlds, paired with a **Three.js interactive gallery** of four hand-selected example planets. The gallery can run as a static site; no Blender installation is needed to browse the exported worlds.

## Explore the four worlds

The public-ready gallery is in **`docs/`** and already includes:

- `docs/worlds/world_01.glb`
- `docs/worlds/world_02.glb`
- `docs/worlds/world_03.glb`
- `docs/worlds/world_04.glb`

You can open `docs/index.html` directly for a local preview (internet required for the Three.js CDN). The included `*.glb.js` backups allow the same worlds to load from `file://` when local GLB fetches are blocked. For a full local HTTP preview, run from this repository's root:

```bash
python3 -m http.server 8000 --directory docs
```

Visit **http://localhost:8000/**. Drag to orbit, scroll/pinch to zoom, and use Previous/Next to switch planets. The viewer imports Three.js from a CDN, so it needs internet access for that library.

**GitHub Pages:** after pushing, select **Settings → Pages → Deploy from a branch → main → /docs**. You may also link to the gallery already embedded in the separate portfolio website.

The original `viewer/` copy is retained as a project source; `docs/` is the publishable copy. The `.glb.js` files are auto-generated browser fallbacks; the original `.glb` geometry is unchanged. The four `.glb` exports are provided from the user's selected sample set.

## Blender generator

Generators live in `generator/` and use the Blender Python API (`bpy`):

| File | Status |
| --- | --- |
| `ScriptExport.py` | Later, expanded Blender generator script; Python syntax checks pass, but not runtime-tested here inside Blender. |
| `blender_low_poly_world_generator_v3.py` | Earlier self-contained generator revision. |
| `ScriptExport(1).py` | Alternate expanded generator snapshot; a one-space indentation error at the city-generation block was corrected. Passes Python syntax checks; **not tested inside Blender**, so treat as experimental. |

To try a generator, open **Blender → Scripting**, load the chosen `.py` file, adjust its configuration constants, and run it. `.py` is the correct extension for a Blender Python script; `.blend` is the scene/project format. Procedural features across the revisions include continents, bodies of water, biomes, elevated terrain, volcanoes and settlements.

`reference/EdenPrimeND1.blend` is a previously saved reference scene, **not verified as a source file for one of these four `.glb` models**.

## Repository layout

- `generator/` — Blender Python source revisions.
- `reference/` — original Blender reference scene.
- `viewer/` — preserved original HTML viewer and a second copy of the four GLBs.
- `docs/` — GitHub Pages-ready interactive gallery including the four example planets.

## Limitations and rights

The generator variants were not run inside Blender during this export. Viewer models were checked for valid glTF binary structure; appearance and interactivity should be confirmed in your browser. Three.js is loaded from a public CDN. No license has been chosen; check any included third-party assets before redistribution.
