"""
Low-Poly Planet / World Generator for Blender
==============================================

Revision tuned to the user's EdenPrime-style example world, including
subdivided/sculpted volcano terrain with a lowered top and subtle center peak.

Design goals baked into this version:
- Subdivision-5 icosphere -> 5,120 logical triangular cells.
- Earth-like worlds with 20%-45% non-ocean coverage.
- 1-5 continents, generated as connected regions.
- Optional continent touching rules and bay carving.
- Lakes and rivers per continent.
- Coast and river refinement happens before stepped elevation is rendered.
- Original logical-cell IDs are preserved on all render faces.
- Export metadata includes continent ownership and generated features.

Run in Blender:
1. Open the Scripting workspace.
2. Load this file in the Text Editor.
3. Adjust CONFIG if desired.
4. Run Script.

No third-party Python packages are required.
"""

import bpy
import bmesh
import json
import math
import os
import random
import heapq
from collections import defaultdict, deque
from mathutils import Vector


# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

CONFIG = {
    "seed": 20260917,
    "planet_name": "GeneratedPlanet",
    "collection_name": "WORLDGEN",
    "base_subdivisions": 5,
    "radius": 10.0,

    # Earth-like coverage / continent layout.
    "land_fraction_min": 0.20,
    "land_fraction_max": 0.45,
    "continent_count_min": 1,
    "continent_count_max": 5,
    "continent_min_size": 18,
    "bay_chance": 0.70,
    "touch_mode_weights": {
        "island": 0.50,
        "touch_limited": 0.25,
        "touch_unlimited": 0.25,
    },

    # Arctic north pole and ice crystals.
    "arctic_pole_chance": 0.50,
    "arctic_seed_latitude_min": 0.72,
    "arctic_biome_latitude_min": 0.78,
    "ice_crystal_cluster_count_min": 2,
    "ice_crystal_cluster_count_max": 4,
    "ice_crystal_max_cells_per_cluster": 12,

    # Continent-scale features.
    "continent_lake_chance": 0.60,
    "lake_max_fraction_of_continent": 0.20,
    "savannah_large_continent_threshold": 0.08,   # fraction of world cells
    "savannah_spawn_chance": 0.20,
    "mesa_spawn_chance": 0.75,
    "mountain_range_count_min": 1,
    "mountain_range_count_max": 3,
    "mountain_range_length_max": 10,
    "volcano_count_min": 0,
    "volcano_count_max": 2,
    "city_count_min": 1,
    "city_count_max": 3,
    "factory_count_min": 1,
    "factory_count_max": 3,

    # Volcano geometry follows the example-world workflow: six-ish original
    # land triangles around one base-mesh vertex are subdivided once, raised
    # into a cone, then the top region is lowered.  The exact center remains
    # a subtle local peak inside the crater.
    "volcano_center_peak_height": 0.66,
    "volcano_crater_edge_height": 0.56,
    "volcano_crater_radius_norm": 0.56,

    # Coast spawning.
    "coast_seed_chance": 0.02,
    "coast_spread_depth": 2,

    # Heights from planet radius.
    "height_ocean": 0.00,
    "height_coast": 0.10,
    "height_land": 0.24,
    "height_lake": 0.18,
    "height_river": 0.17,
    "height_savannah": 0.24,
    "height_oasis": 0.19,
    "height_mesa_min": 0.41,
    "height_mesa_max": 0.57,
    "height_mountain_min": 0.42,
    "height_mountain_max": 0.88,
    # Legacy values retained for compatibility; sculpted volcanoes use the
    # profile values above instead of assigning one height per logical tile.
    "height_volcano_rim": 0.92,
    "height_volcano_crater": 0.62,
    "height_ice_crystal_min": 1.00,
    "height_ice_crystal_max": 1.36,

    # Refinement flags.
    "refine_coasts": True,
    "refine_rivers": True,
    "refine_volcanoes": True,
    "refine_cities": True,
    "refine_factories": True,
    "refine_ice_crystals": True,

    "destructible_terrain": False,
    "write_json_metadata": True,
    "json_filename": "generated_world_metadata.json",
    "create_hidden_cell_grid": True,
}


# ---------------------------------------------------------------------------
# BIOMES / MATERIALS
# ---------------------------------------------------------------------------

BIOME_IDS = {
    "OCEAN": 0,
    "COAST": 1,
    "PLAINS": 2,
    "FOREST": 3,
    "DESERT": 4,
    "SNOW": 5,
    "MOUNTAIN": 6,
    "RIVER": 7,
    "LAKE": 8,
    "MESA": 9,
    "VOLCANO": 10,
    "CITY": 11,
    "FACTORY": 12,
    "CLIFF": 13,
    "SAVANNAH": 14,
    "OASIS": 15,
    "ICE_CRYSTAL": 16,
    "VOLCANO_CRATER": 17,
}

MATERIAL_SPECS = {
    "OCEAN":       ("Biome_Ocean",       (0.035, 0.16, 0.28, 1.0)),
    "COAST":       ("Biome_Coast",       (0.54, 0.45, 0.24, 1.0)),
    "PLAINS":      ("Biome_Plains",      (0.24, 0.48, 0.16, 1.0)),
    "FOREST":      ("Biome_Forest",      (0.07, 0.28, 0.10, 1.0)),
    "DESERT":      ("Biome_Desert",      (0.62, 0.48, 0.22, 1.0)),
    "SNOW":        ("Biome_Snow",        (0.86, 0.90, 0.93, 1.0)),
    "MOUNTAIN":    ("Biome_Mountain",    (0.30, 0.29, 0.27, 1.0)),
    "RIVER":       ("Biome_River",       (0.04, 0.25, 0.42, 1.0)),
    "LAKE":        ("Biome_Lake",        (0.05, 0.22, 0.36, 1.0)),
    "MESA":        ("Biome_Mesa",        (0.46, 0.20, 0.09, 1.0)),
    "VOLCANO":     ("Biome_Volcano",     (0.19, 0.16, 0.15, 1.0)),
    "CITY":        ("Biome_City",        (0.70, 0.55, 0.70, 1.0)),
    "FACTORY":     ("Biome_Factory",     (0.70, 0.63, 0.20, 1.0)),
    "CLIFF":       ("Biome_Cliff",       (0.25, 0.21, 0.17, 1.0)),
    "SAVANNAH":    ("Biome_Savannah",    (0.66, 0.60, 0.24, 1.0)),
    "OASIS":       ("Biome_Oasis",       (0.15, 0.46, 0.35, 1.0)),
    "ICE_CRYSTAL": ("Biome_IceCrystal",  (0.78, 0.90, 0.98, 1.0)),
    "VOLCANO_CRATER": ("Biome_VolcanoCrater", (0.53, 0.20, 0.19, 1.0)),
}

SURFACE_TOP = 0
SURFACE_WALL = 1

WATERLIKE_BIOMES = {"OCEAN", "LAKE", "RIVER", "OASIS"}
SOLID_LAND_BIOMES = {
    "PLAINS", "FOREST", "DESERT", "SNOW", "MOUNTAIN", "MESA",
    "VOLCANO", "CITY", "FACTORY", "COAST", "SAVANNAH", "ICE_CRYSTAL"
}


# ---------------------------------------------------------------------------
# UTILITY
# ---------------------------------------------------------------------------

def edge_key(a, b):
    return (a, b) if a < b else (b, a)


def normalized(v):
    v = Vector(v)
    if v.length == 0:
        return Vector((0.0, 0.0, 1.0))
    return v.normalized()


def cell_rng(seed, cell_id, salt=0):
    return random.Random((seed * 1_000_003) ^ (cell_id * 97_409) ^ (salt * 65_537))


def remove_collection_if_present(name):
    collection = bpy.data.collections.get(name)
    if not collection:
        return
    for obj in list(collection.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.collections.remove(collection)


def ensure_collection(name):
    remove_collection_if_present(name)
    collection = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(collection)
    return collection


def ensure_materials():
    materials = {}
    for biome, (mat_name, rgba) in MATERIAL_SPECS.items():
        mat = bpy.data.materials.get(mat_name)
        if mat is None:
            mat = bpy.data.materials.new(mat_name)
            mat.use_nodes = True
            mat.diffuse_color = rgba
            if mat.node_tree:
                principled = mat.node_tree.nodes.get("Principled BSDF")
                if principled:
                    base = principled.inputs.get("Base Color")
                    rough = principled.inputs.get("Roughness")
                    if base:
                        base.default_value = rgba
                    if rough:
                        rough.default_value = 0.82
        materials[biome] = mat
    return materials


def weighted_choice(rng, mapping):
    items = list(mapping.items())
    total = sum(weight for _, weight in items)
    pick = rng.random() * total
    acc = 0.0
    for key, weight in items:
        acc += weight
        if pick <= acc:
            return key
    return items[-1][0]


def connected_components(cells, adjacency):
    cells = set(cells)
    components = []
    seen = set()
    for cell in cells:
        if cell in seen:
            continue
        q = deque([cell])
        seen.add(cell)
        comp = []
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nb in adjacency[cur]:
                if nb in cells and nb not in seen:
                    seen.add(nb)
                    q.append(nb)
        components.append(comp)
    return components


def bfs_distances(starts, allowed, adjacency):
    allowed = set(allowed)
    dist = {}
    q = deque()
    for s in starts:
        if s in allowed:
            dist[s] = 0
            q.append(s)
    while q:
        cur = q.popleft()
        nd = dist[cur] + 1
        for nb in adjacency[cur]:
            if nb in allowed and nb not in dist:
                dist[nb] = nd
                q.append(nb)
    return dist


def shortest_path(start, goals, allowed, adjacency):
    goals = set(goals)
    allowed = set(allowed)
    if start in goals:
        return [start]
    q = deque([start])
    parent = {start: None}
    while q:
        cur = q.popleft()
        for nb in adjacency[cur]:
            if nb not in allowed or nb in parent:
                continue
            parent[nb] = cur
            if nb in goals:
                path = [nb]
                node = nb
                while parent[node] is not None:
                    node = parent[node]
                    path.append(node)
                path.reverse()
                return path
            q.append(nb)
    return None


def choose_far_apart_cells(rng, centers, count, allowed=None):
    if allowed is None:
        allowed = list(range(len(centers)))
    else:
        allowed = list(allowed)
    if not allowed:
        return []

    chosen = [rng.choice(allowed)]
    chosen_set = set(chosen)

    while len(chosen) < count and len(chosen_set) < len(allowed):
        pool = [c for c in rng.sample(allowed, min(350, len(allowed))) if c not in chosen_set]
        if not pool:
            break

        def separation_score(cell_id):
            return min(1.0 - centers[cell_id].dot(centers[s]) for s in chosen)

        best = max(pool, key=separation_score)
        chosen.append(best)
        chosen_set.add(best)

    return chosen


def random_partition(total, count, rng, min_each):
    if count <= 0:
        return []
    min_total = count * min_each
    if total < min_total:
        # Fall back gracefully.
        sizes = [max(1, total // count)] * count
        for i in range(total - sum(sizes)):
            sizes[i % count] += 1
        return sizes

    remaining = total - min_total
    weights = [0.20 + rng.random() ** 1.3 for _ in range(count)]
    sw = sum(weights)
    sizes = [min_each + int(remaining * (w / sw)) for w in weights]
    while sum(sizes) < total:
        sizes[rng.randrange(count)] += 1
    while sum(sizes) > total:
        idx = max(range(count), key=lambda i: sizes[i])
        if sizes[idx] > min_each:
            sizes[idx] -= 1
        else:
            break
    rng.shuffle(sizes)
    return sizes


def latitude_from_center(center):
    return math.degrees(math.asin(max(-1.0, min(1.0, center.z))))


# ---------------------------------------------------------------------------
# BASE ICOSPHERE / GRAPH
# ---------------------------------------------------------------------------

def build_base_icosphere(subdivisions):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(
        bm,
        subdivisions=subdivisions,
        radius=1.0,
        calc_uvs=False,
    )
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.verts.index_update()
    bm.faces.index_update()
    vertices = [v.co.normalized().copy() for v in bm.verts]
    faces = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    return vertices, faces


def build_face_adjacency(faces):
    edge_to_faces = defaultdict(list)
    for fi, (a, b, c) in enumerate(faces):
        edge_to_faces[edge_key(a, b)].append(fi)
        edge_to_faces[edge_key(b, c)].append(fi)
        edge_to_faces[edge_key(c, a)].append(fi)

    adjacency = [set() for _ in faces]
    for linked_faces in edge_to_faces.values():
        if len(linked_faces) == 2:
            f0, f1 = linked_faces
            adjacency[f0].add(f1)
            adjacency[f1].add(f0)
    return [sorted(nbrs) for nbrs in adjacency], edge_to_faces


def compute_face_centers(unit_vertices, faces):
    centers = []
    for a, b, c in faces:
        center = (unit_vertices[a] + unit_vertices[b] + unit_vertices[c]) / 3.0
        centers.append(center.normalized())
    return centers


def build_vertex_to_faces(vertex_count, faces):
    """Map every base-mesh vertex to its incident logical terrain cells."""
    vertex_to_faces = [[] for _ in range(vertex_count)]
    for face_id, face in enumerate(faces):
        for vertex_id in face:
            vertex_to_faces[vertex_id].append(face_id)
    return vertex_to_faces


# ---------------------------------------------------------------------------
# CONTINENT GENERATION
# ---------------------------------------------------------------------------

def choose_continent_seeds(rng, centers, count, arctic_enabled, config):
    all_cells = list(range(len(centers)))
    seeds = []
    if arctic_enabled:
        north_candidates = [
            i for i, c in enumerate(centers)
            if c.z >= config["arctic_seed_latitude_min"]
        ]
        if not north_candidates:
            north_candidates = [max(range(len(centers)), key=lambda i: centers[i].z)]
        north_seed = max(
            rng.sample(north_candidates, min(40, len(north_candidates))),
            key=lambda i: centers[i].z + rng.uniform(-0.02, 0.02),
        )
        seeds.append(north_seed)
        allowed = [i for i in all_cells if i != north_seed]
        extra = choose_far_apart_cells(rng, centers, max(0, count - 1), allowed=allowed)
        seeds.extend(extra)
    else:
        seeds = choose_far_apart_cells(rng, centers, count)
    return seeds[:count]


def initial_continent_growth(rng, adjacency, centers, target_sizes, seeds):
    n = len(adjacency)
    owner = [-1] * n
    land = set()
    frontier = []
    serial = 0
    sizes = [0] * len(seeds)

    for cid, seed in enumerate(seeds):
        owner[seed] = cid
        land.add(seed)
        sizes[cid] = 1
        for nb in adjacency[seed]:
            cost = rng.uniform(0.0, 0.3)
            heapq.heappush(frontier, (cost, serial, cid, nb, seed))
            serial += 1

    active = {i for i in range(len(seeds)) if sizes[i] < target_sizes[i]}

    while frontier and active:
        cost, _, cid, cell, prev = heapq.heappop(frontier)
        if sizes[cid] >= target_sizes[cid]:
            active.discard(cid)
            continue
        if owner[cell] != -1:
            continue

        # Keep initial continents separate by not claiming a cell already
        # touching another continent.
        if any(owner[nb] not in (-1, cid) for nb in adjacency[cell]):
            continue

        owner[cell] = cid
        land.add(cell)
        sizes[cid] += 1
        if sizes[cid] >= target_sizes[cid]:
            active.discard(cid)

        for nb in adjacency[cell]:
            if owner[nb] != -1:
                continue
            polar = max(0.0, abs(centers[nb].z) - 0.82) * 0.55
            direction_noise = rng.uniform(0.70, 1.34)
            step = cost + direction_noise + polar
            heapq.heappush(frontier, (step, serial, cid, nb, cell))
            serial += 1

    return owner, land, sizes


def owner_to_continent_cells(owner, count):
    continents = {i: [] for i in range(count)}
    for cell_id, cid in enumerate(owner):
        if cid != -1:
            continents[cid].append(cell_id)
    return continents


def coast_of_cell_set(cells, adjacency):
    cells = set(cells)
    return {c for c in cells if any(nb not in cells for nb in adjacency[c])}


def carve_bays(rng, owner, land, continents, adjacency, chance):
    for cid, cells in continents.items():
        if not cells or rng.random() >= chance:
            continue
        cell_set = set(cells)
        coasts = list(coast_of_cell_set(cell_set, adjacency))
        if not coasts:
            continue
        seed = rng.choice(coasts)
        dists = bfs_distances([seed], cell_set, adjacency)
        inward_candidates = [c for c, d in dists.items() if d >= 2]
        if not inward_candidates:
            continue

        current = max(inward_candidates, key=lambda c: dists[c] + rng.uniform(-0.5, 0.5))
        steps = rng.randint(2, min(6, max(2, len(cell_set) // 20 + 2)))
        carved = []
        prev = None
        for _ in range(steps):
            if current not in cell_set:
                break
            # Avoid deleting too much of tiny continents.
            if len(cell_set) - len(carved) <= 8:
                break
            carved.append(current)
            options = [
                nb for nb in adjacency[current]
                if nb in cell_set and nb != prev and dists.get(nb, -1) < dists.get(current, 999)
            ]
            if not options:
                break
            prev, current = current, rng.choice(options)

        for cell in carved:
            owner[cell] = -1
            if cell in land:
                land.remove(cell)

    # Refresh continent lists.
    return owner_to_continent_cells(owner, len(continents))


def limited_touch_score(owner, cid_a, cid_b, adjacency):
    score = 0
    for cell, ocid in enumerate(owner):
        if ocid != cid_a:
            continue
        for nb in adjacency[cell]:
            if owner[nb] == cid_b:
                score += 1
    return score


def bridge_continents(rng, owner, land, continents, adjacency, centers, config):
    count = len(continents)
    if count <= 1:
        return owner_to_continent_cells(owner, count)

    for cid in range(1, count):
        cells = continents.get(cid, [])
        if not cells:
            continue
        mode = weighted_choice(rng, config["touch_mode_weights"])
        if mode == "island":
            continue

        other_ids = [i for i in range(cid) if continents.get(i)]
        if not other_ids:
            continue

        best_pair = None
        best_dist = 999.0
        coast_a = list(coast_of_cell_set(cells, adjacency))
        for oid in other_ids:
            coast_b = list(coast_of_cell_set(continents[oid], adjacency))
            if not coast_b or not coast_a:
                continue
            sample_a = rng.sample(coast_a, min(45, len(coast_a)))
            sample_b = rng.sample(coast_b, min(45, len(coast_b)))
            for a in sample_a:
                for b in sample_b:
                    d = 1.0 - centers[a].dot(centers[b])
                    if d < best_dist:
                        best_dist = d
                        best_pair = (oid, a, b)
        if best_pair is None:
            continue

        oid, start_cell, end_cell = best_pair
        # BFS through ocean only.
        allowed = {i for i, ocid in enumerate(owner) if ocid == -1}
        allowed.add(start_cell)
        allowed.add(end_cell)
        path = shortest_path(start_cell, {end_cell}, allowed, adjacency)
        if not path:
            continue

        interior = [c for c in path[1:-1] if owner[c] == -1]
        for cell in interior:
            owner[cell] = cid
            land.add(cell)

        if mode == "touch_unlimited" and interior:
            # Widen the bridge a bit.
            for cell in list(interior):
                for nb in adjacency[cell]:
                    if owner[nb] == -1 and rng.random() < 0.45:
                        owner[nb] = cid
                        land.add(nb)

        if mode == "touch_limited":
            # Keep limited touches narrow.
            if limited_touch_score(owner, cid, oid, adjacency) > 8:
                # If somehow too wide, trim some newly added cells farthest from start.
                for cell in reversed(interior):
                    if limited_touch_score(owner, cid, oid, adjacency) <= 8:
                        break
                    if owner[cell] == cid:
                        owner[cell] = -1
                        land.discard(cell)

    return owner_to_continent_cells(owner, count)


# ---------------------------------------------------------------------------
# BIOME / FEATURE HELPERS
# ---------------------------------------------------------------------------

def assign_base_climate(centers, land, arctic_enabled, config):
    biome = ["OCEAN"] * len(centers)
    elevation = [config["height_ocean"]] * len(centers)

    for cell in land:
        lat = latitude_from_center(centers[cell])
        abs_lat = abs(lat)
        local = cell_rng(config["seed"], cell, salt=5)
        if arctic_enabled and centers[cell].z >= config["arctic_biome_latitude_min"]:
            base = "SNOW"
        elif abs_lat > 66.0:
            base = "SNOW"
        elif 12.0 <= abs_lat <= 36.0 and local.random() < 0.40:
            base = "DESERT"
        elif abs_lat <= 58.0 and local.random() < 0.42:
            base = "FOREST"
        else:
            base = "PLAINS"
        biome[cell] = base
        elevation[cell] = config["height_land"]
    return biome, elevation


def ocean_shore_distance(continent_cells, adjacency):
    cell_set = set(continent_cells)
    shore = {c for c in cell_set if any(nb not in cell_set for nb in adjacency[c])}
    dist = bfs_distances(shore, cell_set, adjacency)
    return shore, dist


def grow_patch(rng, seed, allowed, adjacency, size, prefer_increasing=None):
    allowed = set(allowed)
    if seed not in allowed:
        return set()
    patch = {seed}
    frontier = [seed]
    while frontier and len(patch) < size:
        current = rng.choice(frontier)
        options = [nb for nb in adjacency[current] if nb in allowed and nb not in patch]
        if prefer_increasing is not None:
            options.sort(key=lambda nb: prefer_increasing.get(nb, 0), reverse=True)
            if len(options) > 3:
                options = options[:3]
        if not options:
            frontier.remove(current)
            continue
        nxt = rng.choice(options)
        patch.add(nxt)
        frontier.append(nxt)
    return patch


def create_continent_lakes_and_rivers(rng, continents, adjacency, biome, elevation, config):
    lake_cells = set()
    river_cells = set()
    river_paths = []
    continent_has_lake = {}

    for cid, cells in continents.items():
        if not cells:
            continent_has_lake[cid] = False
            continue
        cell_set = set(cells)
        ocean_shore, ocean_dist = ocean_shore_distance(cell_set, adjacency)
        eligible = [
            c for c in cells
            if ocean_dist.get(c, 999) >= 2 and biome[c] not in {"MOUNTAIN", "VOLCANO", "CITY", "FACTORY"}
        ]
        if not eligible or rng.random() >= config["continent_lake_chance"]:
            continent_has_lake[cid] = False
            continue

        max_size = max(1, int(len(cells) * config["lake_max_fraction_of_continent"]))
        lake_size = rng.randint(1, max(1, min(max_size, 12)))
        seed = max(rng.sample(eligible, min(25, len(eligible))), key=lambda c: ocean_dist.get(c, 0))
        patch = grow_patch(rng, seed, eligible, adjacency, lake_size)
        if not patch:
            continent_has_lake[cid] = False
            continue

        for c in patch:
            biome[c] = "LAKE"
            elevation[c] = config["height_lake"]
        lake_cells.update(patch)
        continent_has_lake[cid] = True

        # Build one random river from the lake to the ocean coast.
        lake_edge = [c for c in patch if any(nb in cell_set and nb not in patch for nb in adjacency[c])]
        coast_targets = list(ocean_shore)
        if not lake_edge or not coast_targets:
            continue

        endpoint = rng.choice(coast_targets)
        traversable = set(cells) - set(patch)
        traversable.update(lake_edge)
        d_to_endpoint = bfs_distances([endpoint], traversable, adjacency)
        starts = [c for c in lake_edge if c in d_to_endpoint]
        if not starts:
            continue

        current = rng.choice(starts)
        path = [current]
        visited = {current}
        while current != endpoint:
            cur_d = d_to_endpoint.get(current)
            if cur_d is None:
                path = []
                break
            options = [
                nb for nb in adjacency[current]
                if nb in traversable
                and nb not in visited
                and d_to_endpoint.get(nb, 10**9) < cur_d
            ]
            if not options:
                path = []
                break
            best_d = min(d_to_endpoint[nb] for nb in options)
            best = [nb for nb in options if d_to_endpoint[nb] == best_d]
            current = rng.choice(best)
            path.append(current)
            visited.add(current)

        if len(path) >= 2:
            for c in path:
                if biome[c] != "LAKE":
                    biome[c] = "RIVER"
                    elevation[c] = config["height_river"]
                    river_cells.add(c)
            river_paths.append(path)

    return lake_cells, river_cells, river_paths, continent_has_lake


def shore_eligible_land(land, adjacency, biome):
    eligible = set()
    for cell in land:
        if biome[cell] in WATERLIKE_BIOMES or biome[cell] in {"MOUNTAIN", "MESA", "VOLCANO", "CITY", "FACTORY", "ICE_CRYSTAL"}:
            continue
        if any(biome[nb] in {"OCEAN", "LAKE"} for nb in adjacency[cell]):
            eligible.add(cell)
    return eligible


def apply_coasts(rng, land, adjacency, biome, elevation, config):
    eligible = shore_eligible_land(land, adjacency, biome)
    coastal_cells = set()
    for cell in sorted(eligible):
        if rng.random() >= config["coast_seed_chance"]:
            continue
        q = deque([(cell, 0)])
        seen = {cell}
        while q:
            cur, depth = q.popleft()
            if cur in eligible:
                coastal_cells.add(cur)
            if depth >= config["coast_spread_depth"]:
                continue
            for nb in adjacency[cur]:
                if nb in eligible and nb not in seen:
                    seen.add(nb)
                    q.append((nb, depth + 1))

    for cell in coastal_cells:
        biome[cell] = "COAST"
        elevation[cell] = config["height_coast"]
    return coastal_cells


def create_mountain_ranges(rng, continents, adjacency, centers, biome, elevation, config):
    continent_ids = [cid for cid, cells in continents.items() if len(cells) >= 4]
    rng.shuffle(continent_ids)
    target_ranges = rng.randint(config["mountain_range_count_min"], config["mountain_range_count_max"])
    target_ranges = min(target_ranges, len(continent_ids)) if continent_ids else 0

    mountain_cells = set()
    ranges = []

    for cid in continent_ids:
        if len(ranges) >= target_ranges:
            break
        cells = continents[cid]
        cell_set = set(cells)
        ocean_shore, ocean_dist = ocean_shore_distance(cell_set, adjacency)
        candidates = [
            c for c in cells
            if ocean_dist.get(c, 999) >= 2
            and biome[c] not in WATERLIKE_BIOMES
            and biome[c] not in {"COAST", "CITY", "FACTORY", "VOLCANO"}
        ]
        if not candidates:
            continue
        seed = rng.choice(candidates)
        length = rng.randint(3, min(config["mountain_range_length_max"], max(3, len(candidates))))
        current = seed
        prev = None
        created = []
        for _ in range(length):
            if current in created:
                break
            created.append(current)
            local = cell_rng(config["seed"], current, salt=31)
            h = local.uniform(config["height_mountain_min"], config["height_mountain_max"])
            lat = abs(latitude_from_center(centers[current]))
            biome[current] = "SNOW" if (lat > 56.0 and h > config["height_mountain_min"] + 0.05) else "MOUNTAIN"
            elevation[current] = h
            mountain_cells.add(current)
            options = [
                nb for nb in adjacency[current]
                if nb in cell_set
                and nb != prev
                and biome[nb] not in WATERLIKE_BIOMES
                and biome[nb] not in {"COAST", "CITY", "FACTORY", "VOLCANO"}
            ]
            if not options:
                break
            if prev is not None:
                travel = (centers[current] - centers[prev]).normalized()
                def score(nb):
                    direction = (centers[nb] - centers[current])
                    if direction.length == 0:
                        return -999.0
                    return travel.dot(direction.normalized()) + rng.uniform(-0.2, 0.2)
                nxt = max(options, key=score)
            else:
                nxt = rng.choice(options)
            prev, current = current, nxt
        ranges.append(created)

    return mountain_cells, ranges


def create_single_mesa_biome(rng, continents, adjacency, biome, elevation, config):
    if rng.random() >= config["mesa_spawn_chance"]:
        return set()
    continent_ids = [cid for cid, cells in continents.items() if len(cells) >= 8]
    if not continent_ids:
        return set()
    cid = rng.choice(continent_ids)
    cells = continents[cid]
    cell_set = set(cells)
    ocean_shore, ocean_dist = ocean_shore_distance(cell_set, adjacency)
    candidates = [
        c for c in cells
        if ocean_dist.get(c, 999) >= 2 and biome[c] in {"DESERT", "PLAINS", "SAVANNAH"}
    ]
    if not candidates:
        return set()
    seed = rng.choice(candidates)
    size = rng.randint(3, min(9, len(candidates)))
    patch = grow_patch(rng, seed, candidates, adjacency, size)
    for c in patch:
        biome[c] = "MESA"
        local = cell_rng(config["seed"], c, salt=41)
        elevation[c] = local.uniform(config["height_mesa_min"], config["height_mesa_max"])
    return patch


def create_volcanoes(
    rng,
    continents,
    faces,
    unit_vertices,
    vertex_to_faces,
    adjacency,
    biome,
    elevation,
    config,
):
    """
    Create volcanoes from *subdivided land terrain*, matching the example.

    A volcano is centered on an existing base-icosphere vertex.  Every original
    triangle incident to that vertex becomes the volcano footprint (normally six
    logical triangles; the twelve exceptional icosahedral vertices have five).
    Those logical triangles are refined once later during render-mesh creation.

    The render stage then applies a continuous radial height profile to the
    subdivided vertices.  Conceptually it reproduces the Blender workflow:
        1. start with ordinary land triangles,
        2. subdivide them,
        3. raise the patch toward a central point,
        4. lower the top/crater region.
    Because the whole top region is lowered rather than flattening the exact
    center, the center vertex remains a subtle local peak inside the crater.
    """
    refined = set()
    volcanoes = []
    target = rng.randint(config["volcano_count_min"], config["volcano_count_max"])
    if target <= 0:
        return refined, volcanoes

    # Logical terrain eligible to become a volcano.  This intentionally avoids
    # water, coasts, mountains/mesas, settlements, and previously special tiles:
    # the source terrain should be ordinary land, just like the example file.
    eligible_biomes = {"PLAINS", "FOREST", "DESERT", "SAVANNAH", "SNOW"}

    cell_to_continent = {}
    for cid, cells in continents.items():
        for cell in cells:
            cell_to_continent[cell] = cid

    candidates = []
    for vertex_id, incident in enumerate(vertex_to_faces):
        if len(incident) not in (5, 6):
            continue
        if not incident:
            continue

        # Every tile around the candidate vertex must be ordinary land and all
        # must belong to the same generated continent.  That keeps the volcano
        # away from coast/water seams and gives the characteristic hex footprint.
        if any(biome[cell] not in eligible_biomes for cell in incident):
            continue
        continent_ids = {cell_to_continent.get(cell, -1) for cell in incident}
        if len(continent_ids) != 1 or -1 in continent_ids:
            continue

        # Give a little clearance from rivers/lakes/coasts immediately outside
        # the footprint too.
        footprint = set(incident)
        bad_neighbor = False
        for cell in footprint:
            for nb in adjacency[cell]:
                if nb not in footprint and biome[nb] in {"OCEAN", "LAKE", "RIVER", "COAST", "CITY", "FACTORY"}:
                    bad_neighbor = True
                    break
            if bad_neighbor:
                break
        if bad_neighbor:
            continue

        candidates.append(vertex_id)

    rng.shuffle(candidates)
    used_cells = set()

    for center_vertex in candidates:
        if len(volcanoes) >= target:
            break

        footprint = set(vertex_to_faces[center_vertex])
        if footprint & used_cells:
            continue

        # Keep separate volcanoes from overlapping or directly sharing a tile.
        expanded = set(footprint)
        for cell in footprint:
            expanded.update(adjacency[cell])
        if expanded & used_cells:
            continue

        center_dir = unit_vertices[center_vertex].normalized()

        # Outer radius is the largest angular distance from the center vertex to
        # any original vertex in the footprint.  Shared boundary vertices then
        # naturally taper back to normal land height, preventing cracks.
        footprint_vertex_ids = set()
        for cell in footprint:
            footprint_vertex_ids.update(faces[cell])

        max_angle = 0.0
        for vid in footprint_vertex_ids:
            dot = max(-1.0, min(1.0, center_dir.dot(unit_vertices[vid].normalized())))
            max_angle = max(max_angle, math.acos(dot))

        if max_angle <= 1e-8:
            continue

        for cell in footprint:
            biome[cell] = "VOLCANO"
            # Keep logical-tile elevation at ordinary land height.  The visible
            # cone/crater is a sub-tile sculpt applied after subdivision.
            elevation[cell] = config["height_land"]
            refined.add(cell)

        # Boundary edges are the original edges used by exactly one footprint
        # triangle. Their original vertices and subdivision midpoints must stay
        # at normal land height so the sculpt joins surrounding terrain without
        # cracks.
        edge_counts = defaultdict(int)
        for cell in footprint:
            a, b, c = faces[cell]
            edge_counts[edge_key(a, b)] += 1
            edge_counts[edge_key(b, c)] += 1
            edge_counts[edge_key(c, a)] += 1
        boundary_edges = sorted(e for e, count in edge_counts.items() if count == 1)

        volcanoes.append({
            "center_vertex": center_vertex,
            "center_direction": center_dir.copy(),
            "cells": sorted(footprint),
            "outer_angle": max_angle,
            "base_height": config["height_land"],
            "boundary_edges": boundary_edges,
        })
        used_cells.update(expanded)

    return refined, volcanoes

def create_savannahs(rng, continents, adjacency, biome, elevation, config, world_cell_count):
    savannah_cells = set()
    threshold = int(math.ceil(world_cell_count * config["savannah_large_continent_threshold"]))
    for cid, cells in continents.items():
        if len(cells) <= threshold:
            continue
        if rng.random() >= config["savannah_spawn_chance"]:
            continue
        cell_set = set(cells)
        ocean_shore, ocean_dist = ocean_shore_distance(cell_set, adjacency)
        candidates = [
            c for c in cells
            if ocean_dist.get(c, 999) >= 1
            and biome[c] in {"PLAINS", "FOREST", "DESERT"}
            and all(biome[nb] != "OCEAN" for nb in adjacency[c])
        ]
        if not candidates:
            continue
        size = rng.randint(3, min(max(3, len(cells) // 6), 20, len(candidates)))
        seed = rng.choice(candidates)
        patch = grow_patch(rng, seed, candidates, adjacency, size, prefer_increasing=ocean_dist)
        for c in patch:
            biome[c] = "SAVANNAH"
            elevation[c] = config["height_savannah"]
        savannah_cells.update(patch)
    return savannah_cells


def create_oases(rng, adjacency, biome, elevation, config):
    oasis_cells = set()
    desert_cells = {i for i, b in enumerate(biome) if b == "DESERT"}
    for region in connected_components(desert_cells, adjacency):
        if not region:
            continue
        count = rng.randint(1, 2)
        picks = rng.sample(region, min(count, len(region)))
        for cell in picks:
            biome[cell] = "OASIS"
            elevation[cell] = config["height_oasis"]
            oasis_cells.add(cell)
    return oasis_cells


def place_settlements(rng, continents, adjacency, biome, elevation, config):
    """
    Place 1-3 cities and 1-3 industrial districts per planet.

    Cities strongly prefer river-adjacent tiles.  If a rare generated planet has
    no usable river-adjacent land (for example every continent failed its 60%
    lake roll), the minimum-city constraint wins: the fallback places the city
    next to a lake if possible, then on ordinary usable land rather than allowing
    a zero-city world.
    """
    city_cells = set()
    factory_cells = set()
    target_cities = rng.randint(config["city_count_min"], config["city_count_max"])
    target_factories = rng.randint(config["factory_count_min"], config["factory_count_max"])

    all_land = {c for cells in continents.values() for c in cells}
    usable = [
        c for c in all_land
        if biome[c] in {"PLAINS", "FOREST", "DESERT", "SAVANNAH", "SNOW"}
    ]

    # First pass: satisfy the intended near-river rule.
    river_candidates = [
        c for c in usable
        if any(biome[nb] == "RIVER" for nb in adjacency[c])
    ]
    rng.shuffle(river_candidates)
    for cell in river_candidates:
        if len(city_cells) >= target_cities:
            break
        if any(nb in city_cells for nb in adjacency[cell]):
            continue
        city_cells.add(cell)
        biome[cell] = "CITY"
        elevation[cell] = config["height_land"]

    # Fallback only when needed to honor the requested minimum/target count.
    fallback = [
        c for c in usable
        if c not in city_cells and biome[c] in {"PLAINS", "FOREST", "DESERT", "SAVANNAH", "SNOW"}
    ]
    fallback.sort(
        key=lambda c: (
            0 if any(biome[nb] == "LAKE" for nb in adjacency[c]) else 1,
            0 if any(biome[nb] == "RIVER" for nb in adjacency[c]) else 1,
            rng.random(),
        )
    )
    for cell in fallback:
        if len(city_cells) >= target_cities:
            break
        if any(nb in city_cells for nb in adjacency[cell]):
            continue
        city_cells.add(cell)
        biome[cell] = "CITY"
        elevation[cell] = config["height_land"]

    # Industrial districts use separate ordinary land and are kept from directly
    # overlapping cities or one another when space allows.
    factory_candidates = [
        c for c in all_land
        if biome[c] in {"PLAINS", "FOREST", "DESERT", "SAVANNAH", "SNOW"}
    ]
    rng.shuffle(factory_candidates)
    for cell in factory_candidates:
        if len(factory_cells) >= target_factories:
            break
        if cell in city_cells:
            continue
        if any(nb in factory_cells for nb in adjacency[cell]):
            continue
        factory_cells.add(cell)
        biome[cell] = "FACTORY"
        elevation[cell] = config["height_land"]

    # Tiny/feature-dense worlds should still never violate the requested minimum.
    if len(factory_cells) < config["factory_count_min"]:
        emergency = [
            c for c in all_land
            if c not in city_cells and biome[c] not in WATERLIKE_BIOMES
            and biome[c] not in {"VOLCANO", "MESA", "ICE_CRYSTAL"}
        ]
        rng.shuffle(emergency)
        for cell in emergency:
            if len(factory_cells) >= config["factory_count_min"]:
                break
            factory_cells.add(cell)
            biome[cell] = "FACTORY"
            elevation[cell] = config["height_land"]

    return city_cells, factory_cells

def create_ice_crystals(rng, continents, centers, adjacency, biome, elevation, config):
    ice_cells = set()
    cluster_cells = []
    north_candidates = [
        i for i, b in enumerate(biome)
        if b in {"SNOW", "PLAINS", "FOREST", "COAST"} and centers[i].z >= config["arctic_biome_latitude_min"]
    ]
    if not north_candidates:
        return ice_cells, cluster_cells

    cluster_count = rng.randint(
        config["ice_crystal_cluster_count_min"],
        config["ice_crystal_cluster_count_max"],
    )
    north_set = set(north_candidates)
    seeds = choose_far_apart_cells(rng, centers, cluster_count, allowed=north_candidates)
    for seed in seeds:
        cluster_size = rng.randint(1, config["ice_crystal_max_cells_per_cluster"])
        patch = grow_patch(rng, seed, north_set - ice_cells, adjacency, cluster_size)
        if not patch:
            continue
        cluster_list = []
        for c in patch:
            biome[c] = "ICE_CRYSTAL"
            local = cell_rng(config["seed"], c, salt=61)
            elevation[c] = local.uniform(config["height_ice_crystal_min"], config["height_ice_crystal_max"])
            ice_cells.add(c)
            cluster_list.append(c)
        cluster_cells.append(sorted(cluster_list))
    return ice_cells, cluster_cells


# ---------------------------------------------------------------------------
# WORLD GENERATION
# ---------------------------------------------------------------------------

def generate_world_state(unit_vertices, faces, adjacency, centers, config):
    rng = random.Random(config["seed"])
    n = len(faces)

    land_fraction = rng.uniform(config["land_fraction_min"], config["land_fraction_max"])
    continent_count = rng.randint(config["continent_count_min"], config["continent_count_max"])
    arctic_enabled = rng.random() < config["arctic_pole_chance"]

    target_land = max(
        continent_count * config["continent_min_size"],
        int(round(n * land_fraction)),
    )
    target_land = min(target_land, n)

    target_sizes = random_partition(
        target_land,
        continent_count,
        rng,
        config["continent_min_size"],
    )
    seeds = choose_continent_seeds(rng, centers, continent_count, arctic_enabled, config)

    owner, land, sizes = initial_continent_growth(rng, adjacency, centers, target_sizes, seeds)
    continents = owner_to_continent_cells(owner, continent_count)

    # Carve bays before bridges/lakes so they influence coast shape.
    continents = carve_bays(rng, owner, land, continents, adjacency, config["bay_chance"])
    continents = bridge_continents(rng, owner, land, continents, adjacency, centers, config)

    # Refresh after bay/bridge edits.
    continents = owner_to_continent_cells(owner, continent_count)
    land = {i for i, cid in enumerate(owner) if cid != -1}
    continent_sizes = {cid: len(cells) for cid, cells in continents.items()}

    biome, elevation = assign_base_climate(centers, land, arctic_enabled, config)

    lake_cells, river_cells, river_paths, continent_has_lake = create_continent_lakes_and_rivers(
        rng, continents, adjacency, biome, elevation, config
    )

    coastal_cells = apply_coasts(rng, land, adjacency, biome, elevation, config)
    mountain_cells, mountain_ranges = create_mountain_ranges(
        rng, continents, adjacency, centers, biome, elevation, config
    )
    savannah_cells = create_savannahs(
        rng, continents, adjacency, biome, elevation, config, n
    )
    mesa_cells = create_single_mesa_biome(
        rng, continents, adjacency, biome, elevation, config
    )
    vertex_to_faces = build_vertex_to_faces(len(unit_vertices), faces)
    volcano_refine, volcanoes = create_volcanoes(
        rng,
        continents,
        faces,
        unit_vertices,
        vertex_to_faces,
        adjacency,
        biome,
        elevation,
        config,
    )
    oasis_cells = create_oases(rng, adjacency, biome, elevation, config)
    city_cells, factory_cells = place_settlements(
        rng, continents, adjacency, biome, elevation, config
    )

    ice_crystal_cells = set()
    ice_crystal_clusters = []
    if arctic_enabled:
        ice_crystal_cells, ice_crystal_clusters = create_ice_crystals(
            rng, continents, centers, adjacency, biome, elevation, config
        )

    refine_cells = set()
    if config["refine_coasts"]:
        refine_cells.update(coastal_cells)
    if config["refine_rivers"]:
        refine_cells.update(river_cells)
    if config["refine_volcanoes"]:
        refine_cells.update(volcano_refine)
    if config["refine_cities"]:
        refine_cells.update(city_cells)
    if config["refine_factories"]:
        refine_cells.update(factory_cells)
    if config["refine_ice_crystals"]:
        refine_cells.update(ice_crystal_cells)

    return {
        "land": land,
        "continent_owner": owner,
        "continents": continents,
        "continent_sizes": continent_sizes,
        "continent_has_lake": continent_has_lake,
        "biome": biome,
        "elevation": elevation,
        "lake_cells": lake_cells,
        "river_cells": river_cells,
        "river_paths": river_paths,
        "coastal_cells": coastal_cells,
        "mountain_cells": mountain_cells,
        "mountain_ranges": mountain_ranges,
        "mesa_cells": mesa_cells,
        "savannah_cells": savannah_cells,
        "oasis_cells": oasis_cells,
        "volcanoes": volcanoes,
        "volcano_centers": [v["center_vertex"] for v in volcanoes],
        "city_cells": city_cells,
        "factory_cells": factory_cells,
        "refine_cells": refine_cells,
        "arctic_enabled": arctic_enabled,
        "ice_crystal_cells": ice_crystal_cells,
        "ice_crystal_clusters": ice_crystal_clusters,
        "land_fraction": land_fraction,
        "target_land_cells": target_land,
    }


# ---------------------------------------------------------------------------
# CONFORMING LOCAL REFINEMENT
# ---------------------------------------------------------------------------

def build_refinement_directions(unit_vertices, faces, refine_cells):
    direction_vectors = [v.copy() for v in unit_vertices]
    split_edges = set()
    for cell in refine_cells:
        a, b, c = faces[cell]
        split_edges.add(edge_key(a, b))
        split_edges.add(edge_key(b, c))
        split_edges.add(edge_key(c, a))

    midpoint_index = {}
    for e in sorted(split_edges):
        a, b = e
        midpoint = (unit_vertices[a] + unit_vertices[b]).normalized()
        midpoint_index[e] = len(direction_vectors)
        direction_vectors.append(midpoint)
    return direction_vectors, split_edges, midpoint_index


def refined_face_triangles(face, split_edges, midpoint_index):
    a, b, c = face
    eab = edge_key(a, b)
    ebc = edge_key(b, c)
    eca = edge_key(c, a)
    sab = eab in split_edges
    sbc = ebc in split_edges
    sca = eca in split_edges
    count = int(sab) + int(sbc) + int(sca)
    if count == 0:
        return [(a, b, c)]
    mab = midpoint_index.get(eab)
    mbc = midpoint_index.get(ebc)
    mca = midpoint_index.get(eca)
    if count == 1:
        if sab:
            return [(a, mab, c), (mab, b, c)]
        if sbc:
            return [(b, mbc, a), (mbc, c, a)]
        return [(c, mca, b), (mca, a, b)]
    if count == 2:
        if sab and sbc:
            return [(a, mab, c), (mab, mbc, c), (mab, b, mbc)]
        if sbc and sca:
            return [(b, mbc, a), (mbc, mca, a), (mbc, c, mca)]
        return [(c, mca, b), (mca, mab, b), (mca, a, mab)]
    return [(a, mab, mca), (mab, b, mbc), (mca, mbc, c), (mab, mbc, mca)]


# ---------------------------------------------------------------------------
# VISIBLE STEPPED TERRAIN MESH
# ---------------------------------------------------------------------------

def oriented_edge_in_face(face, u, v):
    a, b, c = face
    directed = ((a, b), (b, c), (c, a))
    if (u, v) in directed:
        return (u, v)
    if (v, u) in directed:
        return (v, u)
    raise ValueError("Edge does not belong to face")


def volcano_profile_height(direction, volcano, config):
    """
    Height offset for one subdivided volcano vertex.

    The footprint is the fan of original land triangles around one base-mesh
    vertex.  Subdivision creates the same useful layout as the example: a small
    inner polygon around the original center vertex and an outer ring of smaller
    triangles.  The original modeling operation can be represented as a cone
    whose top region was moved downward.  That preserves a small local peak at
    the exact center instead of flattening it away.

    Boundary vertices are clamped separately in build_render_mesh_data(), so
    this function only describes the sculpted interior.
    """
    center = volcano["center_direction"]
    dot = max(-1.0, min(1.0, center.dot(direction.normalized())))
    angle = math.acos(dot)
    r = max(0.0, min(1.0, angle / volcano["outer_angle"]))

    base = volcano["base_height"]
    center_h = config["volcano_center_peak_height"]
    crater_h = config["volcano_crater_edge_height"]
    crater_r = config["volcano_crater_radius_norm"]

    if r <= crater_r:
        # Lowered top: the center is still a modest peak, and the surrounding
        # subdivided top slopes down slightly toward its perimeter.
        t = r / max(crater_r, 1e-8)
        return center_h * (1.0 - t) + crater_h * t

    # Outside the lowered top, taper the original cone back toward the ordinary
    # land surface.  Actual footprint-boundary directions are hard-clamped to
    # base height to make the seam exact.
    t = (r - crater_r) / max(1.0 - crater_r, 1e-8)
    t = t * t * (3.0 - 2.0 * t)
    return crater_h * (1.0 - t) + base * t

def volcano_material_for_triangle(direction_ids, direction_vectors, volcano, config):
    """Use the example's contrasting inner crater material on the lowered top."""
    centroid = Vector((0.0, 0.0, 0.0))
    for did in direction_ids:
        centroid += direction_vectors[did]
    centroid.normalize()
    dot = max(-1.0, min(1.0, volcano["center_direction"].dot(centroid)))
    r = math.acos(dot) / max(volcano["outer_angle"], 1e-8)
    return "VOLCANO_CRATER" if r <= config["volcano_crater_radius_norm"] else "VOLCANO"


def build_render_mesh_data(unit_vertices, faces, edge_to_faces, world, config):
    direction_vectors, split_edges, midpoint_index = build_refinement_directions(
        unit_vertices,
        faces,
        world["refine_cells"],
    )

    mesh_vertices = []
    mesh_faces = []
    material_biomes = []
    parent_cell_ids = []
    biome_ids = []
    surface_kinds = []

    render_radius = config["radius"]
    biome = world["biome"]
    elevation = world["elevation"]

    def append_triangle(direction_ids, radius_or_radii, mat_biome, parent_cell, surface_kind):
        base = len(mesh_vertices)
        if isinstance(radius_or_radii, (int, float)):
            radii = [radius_or_radii] * len(direction_ids)
        else:
            radii = list(radius_or_radii)
        for direction_id, radius in zip(direction_ids, radii):
            co = direction_vectors[direction_id] * radius
            mesh_vertices.append(tuple(co))
        mesh_faces.append((base, base + 1, base + 2))
        material_biomes.append(mat_biome)
        parent_cell_ids.append(parent_cell)
        biome_ids.append(BIOME_IDS[mat_biome])
        surface_kinds.append(surface_kind)

    volcano_by_cell = {}
    for volcano in world.get("volcanoes", []):
        boundary_direction_ids = set()
        for a, b in volcano.get("boundary_edges", []):
            boundary_direction_ids.add(a)
            boundary_direction_ids.add(b)
            mid = midpoint_index.get(edge_key(a, b))
            if mid is not None:
                boundary_direction_ids.add(mid)
        for cell in volcano["cells"]:
            volcano_by_cell[cell] = (volcano, boundary_direction_ids)

    for cell_id, face in enumerate(faces):
        children = refined_face_triangles(face, split_edges, midpoint_index)
        volcano_entry = volcano_by_cell.get(cell_id)

        for child in children:
            if volcano_entry is None:
                r = render_radius + elevation[cell_id]
                append_triangle(child, r, biome[cell_id], cell_id, SURFACE_TOP)
                continue

            volcano, boundary_direction_ids = volcano_entry

            # Volcanoes are shaped *inside* the subdivided source land tiles.
            # Each child-triangle vertex gets its own radial height rather than
            # assigning one elevation to the whole logical tile.
            radii = []
            for did in child:
                if did in boundary_direction_ids:
                    h = volcano["base_height"]
                else:
                    h = volcano_profile_height(direction_vectors[did], volcano, config)
                radii.append(render_radius + h)

            mat_biome = volcano_material_for_triangle(
                child, direction_vectors, volcano, config
            )
            append_triangle(child, radii, mat_biome, cell_id, SURFACE_TOP)

    eps = 1e-7
    for e, linked_faces in edge_to_faces.items():
        if len(linked_faces) != 2:
            continue
        c0, c1 = linked_faces
        h0 = elevation[c0]
        h1 = elevation[c1]
        if abs(h0 - h1) <= eps:
            continue

        high = c0 if h0 > h1 else c1
        low = c1 if high == c0 else c0
        u, v = e
        u, v = oriented_edge_in_face(faces[high], u, v)
        chain = [u]
        mid = midpoint_index.get(edge_key(u, v))
        if mid is not None:
            chain.append(mid)
        chain.append(v)

        high_r = render_radius + elevation[high]
        low_r = render_radius + elevation[low]
        if biome[low] in {"OCEAN", "LAKE", "RIVER", "OASIS"} or biome[high] in {"OCEAN", "LAKE", "RIVER", "OASIS"}:
            wall_biome = "COAST"
        else:
            wall_biome = "CLIFF"

        for seg_a, seg_b in zip(chain[:-1], chain[1:]):
            a_high = direction_vectors[seg_a] * high_r
            a_low = direction_vectors[seg_a] * low_r
            b_low = direction_vectors[seg_b] * low_r
            b_high = direction_vectors[seg_b] * high_r

            base = len(mesh_vertices)
            mesh_vertices.extend([tuple(a_high), tuple(a_low), tuple(b_low), tuple(b_high)])
            mesh_faces.append((base, base + 1, base + 2))
            material_biomes.append(wall_biome)
            parent_cell_ids.append(high)
            biome_ids.append(BIOME_IDS[wall_biome])
            surface_kinds.append(SURFACE_WALL)
            mesh_faces.append((base, base + 2, base + 3))
            material_biomes.append(wall_biome)
            parent_cell_ids.append(high)
            biome_ids.append(BIOME_IDS[wall_biome])
            surface_kinds.append(SURFACE_WALL)

    return {
        "vertices": mesh_vertices,
        "faces": mesh_faces,
        "material_biomes": material_biomes,
        "parent_cell_ids": parent_cell_ids,
        "biome_ids": biome_ids,
        "surface_kinds": surface_kinds,
        "split_edges": split_edges,
    }


def create_render_object(collection, render_data, materials, config):
    mesh = bpy.data.meshes.new(f'{config["planet_name"]}_Mesh')
    mesh.from_pydata(render_data["vertices"], [], render_data["faces"])
    mesh.update(calc_edges=True)

    obj = bpy.data.objects.new(config["planet_name"], mesh)
    collection.objects.link(obj)

    biome_by_id = [None] * len(BIOME_IDS)
    for biome_name, biome_id in BIOME_IDS.items():
        biome_by_id[biome_id] = biome_name

    for biome_name in biome_by_id:
        mesh.materials.append(materials[biome_name])

    for poly, mat_biome in zip(mesh.polygons, render_data["material_biomes"]):
        poly.material_index = BIOME_IDS[mat_biome]
        poly.use_smooth = False

    parent_attr = mesh.attributes.new(name="parent_cell_id", type="INT", domain="FACE")
    biome_attr = mesh.attributes.new(name="biome_id", type="INT", domain="FACE")
    surface_attr = mesh.attributes.new(name="surface_kind", type="INT", domain="FACE")

    for i, value in enumerate(render_data["parent_cell_ids"]):
        parent_attr.data[i].value = int(value)
    for i, value in enumerate(render_data["biome_ids"]):
        biome_attr.data[i].value = int(value)
    for i, value in enumerate(render_data["surface_kinds"]):
        surface_attr.data[i].value = int(value)

    obj["worldgen_seed"] = int(config["seed"])
    obj["base_subdivisions"] = int(config["base_subdivisions"])
    obj["logical_cell_count"] = 5120 if config["base_subdivisions"] == 5 else 0
    obj["biome_schema"] = json.dumps(BIOME_IDS, sort_keys=True)
    return obj


def create_hidden_cell_grid(collection, unit_vertices, faces, world, config):
    radius = config["radius"] + 0.015
    verts = [tuple(v * radius) for v in unit_vertices]
    mesh = bpy.data.meshes.new(f'{config["planet_name"]}_CellGrid_Mesh')
    mesh.from_pydata(verts, [], faces)
    mesh.update(calc_edges=True)

    obj = bpy.data.objects.new(f'{config["planet_name"]}_CellGrid', mesh)
    collection.objects.link(obj)

    cell_attr = mesh.attributes.new(name="cell_id", type="INT", domain="FACE")
    biome_attr = mesh.attributes.new(name="biome_id", type="INT", domain="FACE")
    elev_attr = mesh.attributes.new(name="elevation", type="FLOAT", domain="FACE")
    continent_attr = mesh.attributes.new(name="continent_id", type="INT", domain="FACE")

    for i in range(len(faces)):
        cell_attr.data[i].value = i
        biome_attr.data[i].value = BIOME_IDS[world["biome"][i]]
        elev_attr.data[i].value = float(world["elevation"][i])
        continent_attr.data[i].value = int(world["continent_owner"][i])

    obj.hide_render = True
    obj.hide_set(True)
    obj["logical_cell_grid"] = True
    return obj


# ---------------------------------------------------------------------------
# METADATA
# ---------------------------------------------------------------------------

def metadata_output_path(config):
    blend_dir = bpy.path.abspath("//")
    if not bpy.data.filepath:
        blend_dir = bpy.app.tempdir
    return os.path.join(blend_dir, config["json_filename"])


def write_metadata(path, faces, centers, adjacency, world, render_data, config):
    cells = []
    for cell_id in range(len(faces)):
        center = centers[cell_id]
        cells.append({
            "id": cell_id,
            "center_unit": [round(center.x, 8), round(center.y, 8), round(center.z, 8)],
            "neighbors": adjacency[cell_id],
            "continent_id": world["continent_owner"][cell_id],
            "biome": world["biome"][cell_id],
            "biome_id": BIOME_IDS[world["biome"][cell_id]],
            "elevation": round(float(world["elevation"][cell_id]), 6),
            "locally_refined": cell_id in world["refine_cells"],
        })

    continents_json = []
    for cid, members in sorted(world["continents"].items()):
        continents_json.append({
            "id": cid,
            "size": len(members),
            "has_lake": bool(world["continent_has_lake"].get(cid, False)),
            "cells": sorted(members),
        })

    data = {
        "schema_version": 2,
        "seed": config["seed"],
        "radius": config["radius"],
        "base_subdivisions": config["base_subdivisions"],
        "logical_cell_count": len(faces),
        "generated_land_fraction": round(world["land_fraction"], 6),
        "target_land_cells": world["target_land_cells"],
        "arctic_enabled": world["arctic_enabled"],
        "biome_ids": BIOME_IDS,
        "surface_kind_ids": {"TOP": SURFACE_TOP, "WALL": SURFACE_WALL},
        "cells": cells,
        "continents": continents_json,
        "render_faces": {
            "parent_cell_id": render_data["parent_cell_ids"],
            "biome_id": render_data["biome_ids"],
            "surface_kind": render_data["surface_kinds"],
        },
        "features": {
            "volcano_centers": world["volcano_centers"],
            "volcanoes": [
                {
                    "center_vertex": v["center_vertex"],
                    "cells": v["cells"],
                    "outer_angle": round(float(v["outer_angle"]), 8),
                    "base_height": round(float(v["base_height"]), 6),
                    "boundary_edges": [list(e) for e in v.get("boundary_edges", [])],
                }
                for v in world["volcanoes"]
            ],
            "river_paths": world["river_paths"],
            "city_cells": sorted(world["city_cells"]),
            "factory_cells": sorted(world["factory_cells"]),
            "lake_cells": sorted(world["lake_cells"]),
            "mesa_cells": sorted(world["mesa_cells"]),
            "savannah_cells": sorted(world["savannah_cells"]),
            "oasis_cells": sorted(world["oasis_cells"]),
            "ice_crystal_cells": sorted(world["ice_crystal_cells"]),
            "ice_crystal_clusters": world["ice_crystal_clusters"],
            "mountain_ranges": world["mountain_ranges"],
            "coastal_cells": sorted(world["coastal_cells"]),
        },
    }

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def generate_planet(config=None):
    if config is None:
        config = CONFIG

    collection = ensure_collection(config["collection_name"])
    materials = ensure_materials()
    unit_vertices, faces = build_base_icosphere(config["base_subdivisions"])
    adjacency, edge_to_faces = build_face_adjacency(faces)
    centers = compute_face_centers(unit_vertices, faces)

    expected_sub5 = 5120
    if config["base_subdivisions"] == 5 and len(faces) != expected_sub5:
        print(
            f"[WORLDGEN] Warning: expected {expected_sub5} faces at subdivision 5, "
            f"but Blender produced {len(faces)}."
        )

    world = generate_world_state(unit_vertices, faces, adjacency, centers, config)
    render_data = build_render_mesh_data(unit_vertices, faces, edge_to_faces, world, config)

    planet_obj = create_render_object(collection, render_data, materials, config)
    planet_obj["logical_cell_count"] = len(faces)

    if config["create_hidden_cell_grid"]:
        create_hidden_cell_grid(collection, unit_vertices, faces, world, config)

    metadata_path = None
    if config["write_json_metadata"]:
        metadata_path = metadata_output_path(config)
        write_metadata(metadata_path, faces, centers, adjacency, world, render_data, config)

    bpy.ops.object.select_all(action="DESELECT")
    planet_obj.select_set(True)
    bpy.context.view_layer.objects.active = planet_obj

    print("")
    print("[WORLDGEN] Complete")
    print(f"[WORLDGEN] Seed: {config['seed']}")
    print(f"[WORLDGEN] Logical cells: {len(faces)}")
    print(f"[WORLDGEN] Render triangles: {len(render_data['faces'])}")
    print(f"[WORLDGEN] Continents: {len([c for c in world['continents'].values() if c])}")
    print(f"[WORLDGEN] Arctic North Pole: {world['arctic_enabled']}")
    print(f"[WORLDGEN] Refined logical cells: {len(world['refine_cells'])}")
    if metadata_path:
        print(f"[WORLDGEN] Metadata: {metadata_path}")
    print("")
    return planet_obj


if __name__ == "__main__":
    generate_planet()
