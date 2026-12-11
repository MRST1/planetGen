
import bpy
import bmesh
import random
import math
import mathutils
from mathutils import Vector

# ==========================================
# SETTINGS
# ==========================================

SUBDIVISIONS = 5
PLANET_RADIUS = 10

CONTINENT_MIN = 4
CONTINENT_MAX = 8

SPOKE_MIN = 8
SPOKE_MAX = 25

# Minimum ocean triangle gap between continents
CONTINENT_GAP = 1

# Ice caps extend this many degrees from each pole
ICE_MIN_ANGLE = 18
ICE_MAX_ANGLE = 25

# How irregular the ice cap boundaries can be
ICE_EDGE_VARIATION = 2.5

# Extra latitude buffer between land and polar ice
POLAR_BUFFER = 7


# ==========================================
# LAKE SETTINGS
# ==========================================

# Probability of 0, 1, or 2 lakes per continent
LAKE_COUNT_WEIGHTS = {
    0: 30,
    1: 55,
    2: 15
}

# Lake area in original Sub-5 triangles
LAKE_SIZE_MIN = 8
LAKE_SIZE_MAX = 25

# Six directional expansion strengths
LAKE_AXIS_MIN = 2
LAKE_AXIS_MAX = 7

# Probability that all six axes are equal
LAKE_UNIFORM_CHANCE = 0.10

# Irregularity of the shoreline
LAKE_EDGE_NOISE = 0.12

# Minimum unchanged land tiles between a lake
# and another water body (ocean, bay, or lake)
LAKE_WATER_CLEARANCE = 4

# Placement attempts per lake
LAKE_ATTEMPTS = 100


# ==========================================
# RIVER SETTINGS
# ==========================================

# Chance that a lake gets an ocean outlet
RIVER_CHANCE_PER_LAKE = 1.0

# Number and strength of deliberate river bends
RIVER_BEND_COUNT = 3
RIVER_BEND_FRACTION = 0.20

# Higher values encourage less direct routes
RIVER_WANDER = 0.3

# Number of possible coastal destinations to try
RIVER_TARGET_TRIES = 25

# Avoid this many face rings around OTHER lakes
RIVER_OTHER_LAKE_CLEARANCE = 1


# Fraction inset from either end of a crossed edge
# 0.30 = river occupies 40% of the edge
# 0.35 = river occupies 30% of the edge
RIVER_EDGE_INSET = 0.33


RIVER_BANK_FRACTION = 0.22

RIVER_MEANDER_AMPLITUDE = 2.5
RIVER_MEANDER_WAVELENGTH = 12.0
RIVER_MEANDER_WEIGHT = 0.25

RIVER_RANDOMNESS = 0.22
RIVER_REVERSE_PENALTY = 2.0

RIVER_ROUTE_ATTEMPTS = 12
RIVER_OTHER_LAKE_CLEARANCE = 1


# ==========================================
# BAY SETTINGS
# ==========================================

# Probability weights for each bay count
# These add up to 100, but don't strictly have to.
BAY_COUNT_WEIGHTS = {
    0: 5,
    1: 10,
    2: 45,
    3: 30,
    4: 10
}

# Total area in Subdivision-5 triangles
BAY_SIZE_MIN = 10
BAY_SIZE_MAX = 30

# Relative expansion strength in each of 6 directions
BAY_AXIS_MIN = 8
BAY_AXIS_MAX = 16

# Chance that all six directions have equal strength
# 0.0 = always random, 1.0 = always equal
BAY_UNIFORM_CHANCE = 0.10

# Small amount of boundary irregularity
BAY_EDGE_NOISE = 10

BAY_MOUTH_WIDTH = 4
BAY_SEPARATION = 4
BAY_ATTEMPTS = 100

# VOLCANO PARAMETERS


VOLCANO_CUTS = 2

# Additional grassland rings required around
# the six-triangle volcanic footprint
VOLCANO_COAST_CLEARANCE = 1

VOLCANO_ROCK_COLOR = (0.22, 0.20, 0.20, 1.0)
VOLCANO_LAVA_COLOR = (0.80, 0.08, 0.035, 1.0)

VOLCANO_TERRAIN_CODE = 5



# Set to a number (e.g. 42) for repeatable results
RANDOM_SEED = None
rng = random.Random(RANDOM_SEED)


# ==========================================
# PLANET GENERATION
# ==========================================

collection = bpy.data.collections.new("Generated Planet")
bpy.context.scene.collection.children.link(collection)

mesh = bpy.data.meshes.new("PlanetMesh")
planet = bpy.data.objects.new("Planet", mesh)
collection.objects.link(planet)

bm = bmesh.new()
bmesh.ops.create_icosphere(
    bm,
    subdivisions=SUBDIVISIONS,
    radius=PLANET_RADIUS
)
bm.to_mesh(mesh)
bm.free()

for face in mesh.polygons:
    face.use_smooth = False


# ==========================================
# MATERIALS
# ==========================================

def make_material(name, color):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = color
    mat.use_nodes = True

    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = color

    planet.data.materials.append(mat)
    return mat


ocean = make_material(
    "Ocean", (0.223, 0.475, 0.906, 1)
)

land = make_material(
    "Land", (0.2, 0.6, 0.2, 1)
)

ice = make_material(
    "Polar Ice", (0.85, 0.94, 1.0, 1)
)


# ==========================================
# TRIANGLE DATA
# ==========================================

face_centers = [
    face.center.copy() for face in mesh.polygons
]

face_directions = [
    center.normalized() for center in face_centers
]

# Group triangles around each vertex
vertex_faces = [[] for _ in mesh.vertices]

for face in mesh.polygons:
    for v in face.vertices:
        vertex_faces[v].append(face.index)

# Find all 6-triangle hexagons
hexagons = [
    (v, set(faces))
    for v, faces in enumerate(vertex_faces)
    if len(faces) == 6
]

# Find neighboring triangles sharing an edge
face_neighbors = [
    set() for _ in mesh.polygons
]

edge_owner = {}

for face in mesh.polygons:
    for edge in face.edge_keys:
        edge = tuple(sorted(edge))

        if edge in edge_owner:
            other = edge_owner[edge]

            face_neighbors[face.index].add(other)
            face_neighbors[other].add(face.index)
        else:
            edge_owner[edge] = face.index


# ==========================================
# CONTINENT IDS
# ==========================================

# -1 = Ice
#  0 = Ocean
#  1+ = Continent ID

continent_ids = mesh.attributes.new(
    name="continent_id",
    type="INT",
    domain="FACE"
)

owner = [0] * len(mesh.polygons)


# ==========================================
# POLAR ICE CAPS
# ==========================================

north_size = rng.uniform(
    ICE_MIN_ANGLE, ICE_MAX_ANGLE
)

south_size = rng.uniform(
    ICE_MIN_ANGLE, ICE_MAX_ANGLE
)

north_phase = rng.uniform(0, 2 * math.pi)
south_phase = rng.uniform(0, 2 * math.pi)

# Faces allowed to become land
land_allowed = [False] * len(mesh.polygons)

for i, direction in enumerate(face_directions):

    longitude = math.atan2(
        direction.y, direction.x
    )

    # Small smooth variations along each ice boundary
    north_edge = north_size + ICE_EDGE_VARIATION * (
        math.sin(3 * longitude + north_phase)
        + 0.35 * math.sin(5 * longitude + north_phase)
    )

    south_edge = south_size + ICE_EDGE_VARIATION * (
        math.sin(3 * longitude + south_phase)
        + 0.35 * math.sin(5 * longitude + south_phase)
    )

    z = max(-1.0, min(1.0, direction.z))

    north_angle = math.degrees(math.acos(z))
    south_angle = 180 - north_angle

    # Generate connected polar regions
    if (north_angle <= north_edge or
            south_angle <= south_edge):

        mesh.polygons[i].material_index = 2
        owner[i] = -1
        continent_ids.data[i].value = -1

    else:
        mesh.polygons[i].material_index = 0

    # Prevent continents from entering polar regions
    land_allowed[i] = (
        north_angle > north_edge + POLAR_BUFFER
        and
        south_angle > south_edge + POLAR_BUFFER
    )


# ==========================================
# GEOMETRY HELPERS
# ==========================================

def point_in_polygon(point, polygon):
    """Test whether a 2D point lies inside a polygon."""
    x, y = point
    inside = False

    for i in range(len(polygon)):
        ax, ay = polygon[i]
        bx, by = polygon[(i + 1) % len(polygon)]

        if (ay > y) != (by > y):
            crossing = (
                (bx - ax) * (y - ay) / (by - ay) + ax
            )
            if x < crossing:
                inside = not inside

    return inside


# Faces blocked by existing continents and their
# surrounding ocean buffer
blocked_faces = set()


def available(face_index):
    return (
        owner[face_index] == 0
        and land_allowed[face_index]
        and face_index not in blocked_faces
    )


# ==========================================
# CONTINENT EXPANSION
# ==========================================

def generate_continent(center_vertex, seed_faces):

    origin = mesh.vertices[center_vertex].co.copy()
    normal = origin.normalized()

    # Create local tangent-plane axes
    reference = (
        Vector((0, 0, 1))
        if abs(normal.z) < 0.9
        else Vector((0, 1, 0))
    )

    axis_x = reference.cross(normal).normalized()
    axis_y = normal.cross(axis_x).normalized()

    positions = {}

    def project(face_index):
        if face_index not in positions:
            offset = face_centers[face_index] - origin
            positions[face_index] = (
                offset.dot(axis_x),
                offset.dot(axis_y)
            )

        return positions[face_index]

    # Sort the six seed faces around the center
    ordered = sorted(
        seed_faces,
        key=lambda i: math.atan2(
            project(i)[1], project(i)[0]
        )
    )

    spoke_faces = set()
    endpoints = []
    spoke_lengths = []

    # Extend one spoke through each hexagon side
    for seed_face in ordered:

        dx, dy = project(seed_face)
        magnitude = math.hypot(dx, dy)

        dx /= magnitude
        dy /= magnitude

        # The neighbor outside the original hexagon
        outside = (
            face_neighbors[seed_face] - seed_faces
        )

        if len(outside) != 1:
            return None

        current = next(iter(outside))

        if not available(current):
            return None

        length = rng.randint(SPOKE_MIN, SPOKE_MAX)
        path = [current]

        # Grow the spoke outward
        for step in range(length - 1):

            cx, cy = project(current)
            current_forward = cx * dx + cy * dy

            best = None
            best_score = -float("inf")

            for neighbor in face_neighbors[current]:

                if (neighbor in seed_faces
                        or neighbor in path
                        or not available(neighbor)):
                    continue

                px, py = project(neighbor)

                forward = px * dx + py * dy

                # Must move outward
                if forward <= current_forward + 0.00001:
                    continue

                # Penalize movement sideways
                sideways = abs(dx * py - dy * px)

                score = forward - 1.1 * sideways

                if score > best_score:
                    best_score = score
                    best = neighbor

            if best is None:
                return None

            current = best
            path.append(current)

        spoke_faces.update(path)
        endpoints.append(project(current))
        spoke_lengths.append(length)

    # Connect the six spoke endpoints
    # by filling all triangles inside the polygon
    region = set(seed_faces) | spoke_faces

    min_x = min(p[0] for p in endpoints)
    max_x = max(p[0] for p in endpoints)
    min_y = min(p[1] for p in endpoints)
    max_y = max(p[1] for p in endpoints)

    for i in range(len(mesh.polygons)):

        # Ignore the far side of the sphere
        if face_directions[i].dot(normal) < 0.4:
            continue

        px, py = project(i)

        if not (min_x <= px <= max_x
                and min_y <= py <= max_y):
            continue

        if point_in_polygon((px, py), endpoints):

            # Reject regions intersecting polar buffers
            # or previously generated continents
            if not available(i):
                return None

            region.add(i)

    if not all(available(i) for i in region):
        return None

    # Keep the connected component containing the seed
    connected = set(seed_faces)
    stack = list(seed_faces)

    while stack:
        current = stack.pop()

        for neighbor in face_neighbors[current]:
            if (neighbor in region
                    and neighbor not in connected):
                connected.add(neighbor)
                stack.append(neighbor)

    # Every spoke must connect to the landmass
    if not spoke_faces.issubset(connected):
        return None

    return connected, spoke_lengths


# ==========================================
# SPAWN CONTINENTS ONE AT A TIME
# ==========================================

continent_count = rng.randint(
    CONTINENT_MIN, CONTINENT_MAX
)

marker_collection = bpy.data.collections.new(
    "Continent Markers"
)
collection.children.link(marker_collection)

for continent_id in range(1, continent_count + 1):

    # Try randomly ordered seed locations
    candidates = list(hexagons)
    rng.shuffle(candidates)

    result = None

    for center_vertex, seed_faces in candidates:

        if not all(available(i) for i in seed_faces):
            continue

        attempt = generate_continent(
            center_vertex, seed_faces
        )

        if attempt is not None:
            region, spoke_lengths = attempt
            result = (center_vertex, region, spoke_lengths)
            break

    if result is None:
        print("No valid continent location remaining.")
        break

    center_vertex, region, spoke_lengths = result

    # Mark all the new continent faces
    for face_index in region:

        mesh.polygons[face_index].material_index = 1
        continent_ids.data[face_index].value = continent_id
        owner[face_index] = continent_id

    # Create identifiable continent marker
    marker = bpy.data.objects.new(
        f"Continent_{continent_id:02d}", None
    )

    marker_collection.objects.link(marker)

    marker.parent = planet
    marker.location = (
        mesh.vertices[center_vertex].co.copy()
    )

    marker.empty_display_type = 'PLAIN_AXES'
    marker.empty_display_size = 0.25

    marker["continent_id"] = continent_id
    marker["face_count"] = len(region)
    marker["spoke_lengths"] = spoke_lengths

    # Reserve two ocean rings around the continent
    blocked_faces.update(region)
    ring = set(region)

    for step in range(CONTINENT_GAP):
        ring = {
            neighbor
            for face_index in ring
            for neighbor in face_neighbors[face_index]
        }

        blocked_faces.update(ring)

planet["continent_count"] = max(owner)




# ==========================================
# BAY GENERATION
# ==========================================

bay_ids = mesh.attributes.new(
    name="bay_id",
    type="INT",
    domain="FACE"
)


def largest_ocean_region():
    """Return the largest connected body of ocean."""

    unseen = {
        i for i, value in enumerate(owner)
        if value == 0
    }

    biggest = set()

    while unseen:
        start = unseen.pop()
        component = {start}
        stack = [start]

        while stack:
            current = stack.pop()

            for neighbor in face_neighbors[current]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    component.add(neighbor)
                    stack.append(neighbor)

        if len(component) > len(biggest):
            biggest = component

    return biggest


def still_connected(faces):
    """Check that the remaining land is connected."""

    if not faces:
        return False

    start = next(iter(faces))
    visited = {start}
    stack = [start]

    while stack:
        current = stack.pop()

        for neighbor in face_neighbors[current]:
            if neighbor in faces and neighbor not in visited:
                visited.add(neighbor)
                stack.append(neighbor)

    return len(visited) == len(faces)


def expand_faces(face_set, rings):
    """Return faces plus surrounding rings."""

    expanded = set(face_set)
    frontier = set(face_set)

    for _ in range(rings):
        frontier = {
            n
            for f in frontier
            for n in face_neighbors[f]
        } - expanded

        expanded.update(frontier)

    return expanded


def choose_bay_count():
    """Choose a bay count using configurable weights."""

    counts = list(BAY_COUNT_WEIGHTS.keys())
    weights = list(BAY_COUNT_WEIGHTS.values())

    return rng.choices(
        counts,
        weights=weights,
        k=1
    )[0]


def choose_bay_axes():
    """Choose six directional expansion strengths."""

    if rng.random() < BAY_UNIFORM_CHANCE:
        value = rng.randint(
            BAY_AXIS_MIN, BAY_AXIS_MAX
        )
        return [value] * 6

    return [
        rng.randint(BAY_AXIS_MIN, BAY_AXIS_MAX)
        for _ in range(6)
    ]


def directional_radius(angle, axes, rotation):
    """
    Interpolate the six axis strengths.

    Equal axes produce a circular distance field.
    Unequal axes produce an asymmetric one.
    """

    angle = (angle - rotation) % (2 * math.pi)

    sector = angle / (math.pi / 3)

    index = int(sector) % 6
    fraction = sector - int(sector)

    # Smooth interpolation between adjacent axes
    t = fraction * fraction * (3 - 2 * fraction)

    first = axes[index]
    second = axes[(index + 1) % 6]

    return first * (1 - t) + second * t


def make_bay(continent_id, target_size, main_ocean, avoid):
    """
    Carve an ocean-connected bay with a narrow entrance
    and a six-axis, variably shaped inland basin.
    """

    land_faces = {
        i for i, value in enumerate(owner)
        if value == continent_id
    }

    if len(land_faces) <= target_size + 3:
        return None

    coastal = [
        f for f in land_faces
        if f not in avoid
        and any(
            n in main_ocean
            for n in face_neighbors[f]
        )
    ]

    if not coastal:
        return None

    rng.shuffle(coastal)

    # Try several possible coastal entrances
    for attempt in range(BAY_ATTEMPTS):

        seed = coastal[attempt % len(coastal)]

        sea_neighbors = [
            n for n in face_neighbors[seed]
            if n in main_ocean
        ]

        if not sea_neighbors:
            continue

        sea = rng.choice(sea_neighbors)

        # Determine an inward direction along the sphere
        normal = face_centers[seed].normalized()

        inland = (
            face_centers[seed] - face_centers[sea]
        )

        inland -= normal * inland.dot(normal)

        if inland.length_squared < 1e-10:
            continue

        inland.normalize()

        # Entrance begins with a single coastal face
        bay = {seed}

        # Optionally widen the mouth
        for _ in range(max(0, BAY_MOUTH_WIDTH - 1)):

            candidates = {
                n
                for f in bay
                for n in face_neighbors[f]
                if n in land_faces
                and n not in bay
                and n not in avoid
                and any(
                    w in main_ocean
                    for w in face_neighbors[n]
                )
            }

            if not candidates:
                break

            bay.add(rng.choice(sorted(candidates)))

        # Extend a short passage into the continent
        spine_steps = max(
            2,
            min(4, round(math.sqrt(target_size) / 2))
        )

        current = seed
        success = True

        for _ in range(spine_steps):

            options = []

            for n in face_neighbors[current]:

                if n not in land_faces:
                    continue

                if n in bay or n in avoid:
                    continue

                # Do not open another coast.
                if any(
                    owner[w] != continent_id
                    for w in face_neighbors[n]
                ):
                    continue

                move = (
                    face_centers[n] - face_centers[current]
                )

                forward = move.dot(inland)

                if forward <= 0:
                    continue

                score = (
                    move.normalized().dot(inland)
                    + rng.uniform(-0.20, 0.20)
                )

                options.append((score, n))

            if not options:
                success = False
                break

            current = max(options)[1]
            bay.add(current)

        if not success or len(bay) > target_size:
            continue

        # The inland end is the basin center
        center = face_centers[current]

        normal = center.normalized()

        axis_x = (
            inland - normal * inland.dot(normal)
        ).normalized()

        axis_y = normal.cross(axis_x).normalized()

        # Randomize six expansion directions
        axes = choose_bay_axes()
        rotation = rng.uniform(0, 2 * math.pi)

        def shape_score(f):
            """
            Lower score = preferred for bay expansion.
            """

            offset = face_centers[f] - center

            x = offset.dot(axis_x)
            y = offset.dot(axis_y)

            distance = math.hypot(x, y)
            angle = math.atan2(y, x)

            radius = directional_radius(
                angle, axes, rotation
            )

            return (
                distance / radius
                + rng.uniform(
                    -BAY_EDGE_NOISE,
                    BAY_EDGE_NOISE
                )
            )

        # Grow the inland basin one face at a time
        while len(bay) < target_size:

            frontier = {
                n
                for f in bay
                for n in face_neighbors[f]
                if n in land_faces
                and n not in bay
                and n not in avoid
                and all(
                    owner[w] == continent_id
                    for w in face_neighbors[n]
                )
            }

            if not frontier:
                success = False
                break

            # Prefer growth in the six chosen directions
            next_face = min(
                sorted(frontier),
                key=shape_score
            )

            bay.add(next_face)

        if not success:
            continue

        # Make sure the bay did not split the continent
        remaining_land = land_faces - bay

        if not still_connected(remaining_land):
            continue

        # The bay is connected to the ocean through
        # its entrance, and every new face was added
        # adjacent to an existing bay face.
        return bay, axes

    return None


# ==========================================
# APPLY BAYS TO CONTINENTS
# ==========================================

main_ocean = largest_ocean_region()

bay_number = 0
total_continents = max(owner)

for cid in range(1, total_continents + 1):

    wanted = choose_bay_count()

    previously_carved = set()
    carved_sizes = []
    carved_axes = []

    for _ in range(wanted):

        target_size = rng.randint(
            BAY_SIZE_MIN,
            BAY_SIZE_MAX
        )

        avoid = expand_faces(
            previously_carved,
            BAY_SEPARATION
        )

        result = make_bay(
            cid,
            target_size,
            main_ocean,
            avoid
        )

        if result is None:
            print(
                f"Continent {cid}: "
                f"Bay placement failed, "
                f"target size {target_size}"
            )
            continue

        bay, axes = result

        bay_number += 1

        # Reclaim these faces for the ocean
        for f in bay:

            owner[f] = 0
            mesh.polygons[f].material_index = 0
            continent_ids.data[f].value = 0
            bay_ids.data[f].value = bay_number

        previously_carved.update(bay)

        carved_sizes.append(len(bay))
        carved_axes.append(axes)

    # Update the continent marker
    marker = marker_collection.objects.get(
        f"Continent_{cid:02d}"
    )

    if marker is not None:

        marker["bay_count"] = len(carved_sizes)
        marker["bay_sizes"] = carved_sizes

        # Store axis data as a readable string
        marker["bay_axes"] = str(carved_axes)

        marker["face_count"] = sum(
            value == cid for value in owner
        )

    print(
        f"Continent {cid}: "
        f"requested {wanted} bays, "
        f"generated {len(carved_sizes)}"
    )

planet["bay_count"] = bay_number

mesh.update()

print("Total bays generated:", bay_number)



# ==========================================
# LAKE GENERATION
# ==========================================

# Create a separate lake material
lake_mat = make_material(
    "Lake", (0.18, 0.52, 0.83, 1)
)

lake_material_index = len(mesh.materials) - 1

# Store a unique lake ID on each lake triangle
# 0 = Not a lake
# 1+ = Lake ID
lake_ids = mesh.attributes.new(
    name="lake_id",
    type="INT",
    domain="FACE"
)


def choose_lake_count():
    return rng.choices(
        list(LAKE_COUNT_WEIGHTS.keys()),
        weights=list(LAKE_COUNT_WEIGHTS.values()),
        k=1
    )[0]


def choose_lake_axes():
    if rng.random() < LAKE_UNIFORM_CHANCE:
        value = rng.randint(
            LAKE_AXIS_MIN,
            LAKE_AXIS_MAX
        )
        return [value] * 6

    return [
        rng.randint(LAKE_AXIS_MIN, LAKE_AXIS_MAX)
        for _ in range(6)
    ]


def lake_directional_radius(angle, axes, rotation):
    """Smoothly interpolate the six axis strengths."""

    angle = (angle - rotation) % (2 * math.pi)

    sector = angle / (math.pi / 3)
    index = int(sector) % 6
    fraction = sector - int(sector)

    t = fraction * fraction * (3 - 2 * fraction)

    return (
        axes[index] * (1 - t)
        + axes[(index + 1) % 6] * t
    )


def lake_exclusion_zone():
    """
    Exclude all water and the specified number
    of surrounding triangle rings.
    """

    water_faces = {
        i for i, value in enumerate(owner)
        if value in (0, -2)
    }

    return expand_faces(
        water_faces,
        LAKE_WATER_CLEARANCE
    )


def make_lake(continent_id, target_size):
    """
    Generate a connected, irregular lake.

    All lake faces must be sufficiently far
    from existing water, and the continent
    must remain connected after carving.
    """

    land_faces = {
        i for i, value in enumerate(owner)
        if value == continent_id
    }

    if len(land_faces) <= target_size:
        return None

    # Water and its surrounding buffer are forbidden.
    blocked = lake_exclusion_zone()

    eligible = sorted(land_faces - blocked)

    if len(eligible) < target_size:
        return None

    rng.shuffle(eligible)

    for seed in eligible[:LAKE_ATTEMPTS]:

        center = face_centers[seed]
        normal = center.normalized()

        # Construct local tangent-plane axes
        reference = (
            Vector((0, 0, 1))
            if abs(normal.z) < 0.9
            else Vector((0, 1, 0))
        )

        axis_x = reference.cross(normal).normalized()
        axis_y = normal.cross(axis_x).normalized()

        # Typical distance between neighboring face centers
        step_size = sum(
            (face_centers[n] - center).length
            for n in face_neighbors[seed]
        ) / len(face_neighbors[seed])

        # Generate six independent expansion strengths
        axes = choose_lake_axes()
        rotation = rng.uniform(0, 2 * math.pi)

        lake = {seed}
        noise_cache = {}

        def shape_score(f):
            """
            Lower scores are preferred.

            Distance is normalized by the desired
            radius in that direction.
            """

            offset = face_centers[f] - center

            x = offset.dot(axis_x)
            y = offset.dot(axis_y)

            distance = math.hypot(x, y) / step_size
            angle = math.atan2(y, x)

            radius = lake_directional_radius(
                angle, axes, rotation
            )

            # Generate each face's noise only once
            if f not in noise_cache:
                noise_cache[f] = rng.uniform(
                    -LAKE_EDGE_NOISE,
                    LAKE_EDGE_NOISE
                )

            return (
                distance / max(radius, 0.001)
                + noise_cache[f]
            )

        success = True

        # Expand one adjacent triangle at a time
        while len(lake) < target_size:

            frontier = {
                n
                for f in lake
                for n in face_neighbors[f]
                if n in eligible_set
            } if False else None

            # Actual eligible neighboring faces
            frontier = {
                n
                for f in lake
                for n in face_neighbors[f]
                if n in land_faces
                and n not in blocked
                and n not in lake
            }

            if not frontier:
                success = False
                break

            next_face = min(
                sorted(frontier),
                key=shape_score
            )

            lake.add(next_face)

        if not success:
            continue

        # Check that carving the lake does not
        # disconnect the continent.
        remaining_land = land_faces - lake

        if not still_connected(remaining_land):
            continue

        return lake, axes

    return None


# ==========================================
# APPLY LAKES TO CONTINENTS
# ==========================================

lake_number = 0

total_continents = max(
    (value for value in owner if value > 0),
    default=0
)

for cid in range(1, total_continents + 1):

    wanted = choose_lake_count()

    generated_sizes = []
    generated_axes = []

    for _ in range(wanted):

        target_size = rng.randint(
            LAKE_SIZE_MIN,
            LAKE_SIZE_MAX
        )

        result = make_lake(
            cid,
            target_size
        )

        if result is None:
            print(
                f"Continent {cid}: "
                f"Could not place lake of size {target_size}"
            )
            continue

        lake, axes = result

        lake_number += 1

        for f in lake:

            # -2 means lake in our terrain state list
            owner[f] = -2

            # Use the lake material
            mesh.polygons[f].material_index = (
                lake_material_index
            )

            # Record the unique lake ID
            lake_ids.data[f].value = lake_number

            # Keep the original continent_id
            # so we know which continent contains it.

        generated_sizes.append(len(lake))
        generated_axes.append(axes)

    # Update the continent's marker
    marker = marker_collection.objects.get(
        f"Continent_{cid:02d}"
    )

    if marker is not None:

        marker["lake_count"] = len(generated_sizes)
        marker["lake_sizes"] = generated_sizes
        marker["lake_axes"] = str(generated_axes)

        marker["face_count"] = sum(
            value == cid for value in owner
        )

    print(
        f"Continent {cid}: "
        f"requested {wanted} lakes, "
        f"generated {len(generated_sizes)}"
    )

planet["lake_count"] = lake_number

mesh.update()

print("Total lakes generated:", lake_number)


mesh.update()

# START OF RIVER
# ============================================================
# RIVERS v3: parent-cell routing + ONE local subdivision
# Paste AFTER lake generation, replacing ALL older river code.
# Requires: mesh, planet, owner, continent_ids, lake_ids,
# face_neighbors, face_centers, rng, make_material,
# PLANET_RADIUS, bpy (from earlier sections).
# ============================================================

import heapq
import math
from collections import defaultdict
from mathutils import Vector

# -----------------------------
# SETTINGS
# -----------------------------
RIVER_CHANCE_PER_LAKE = 1.0
RIVER_ROUTE_ATTEMPTS = 18
RIVER_OTHER_LAKE_CLEARANCE = 1
RIVER_PATH_SEPARATION = 0

# Big, deliberate S-bends in the ORIGINAL face route.
# Amplitude is measured in original tile widths.
RIVER_MEANDER_AMPLITUDE = 2.6
RIVER_MEANDER_PERIOD = 11.0     # tile widths per wave
RIVER_MEANDER_PULL = 0.65
RIVER_RANDOMNESS = 0.14
RIVER_REVERSE_PENALTY = 1.5

# One parent face -> four children. A river may use 1 or 3.
# Larger bias makes the narrow, 1-child crossings more common.
RIVER_CORNER_SWITCH_COST = 2.0
RIVER_SIDE_WAVE_BIAS = 0.3
RIVER_SIDE_WAVE_PERIOD = 9.0

# -----------------------------
# SNAPSHOT UNMODIFIED SUB-5 GRID
# -----------------------------
base_mesh = mesh
base_vertices = [v.co.copy() for v in mesh.vertices]
base_faces = [tuple(p.vertices) for p in mesh.polygons]
base_materials = [p.material_index for p in mesh.polygons]
base_smooth = [p.use_smooth for p in mesh.polygons]
base_face_count = len(base_faces)

river_mat = make_material('River', (0.18, 0.44, 0.79, 1.0))
river_mat_index = len(mesh.materials) - 1

lakes = defaultdict(set)
for fi, kind in enumerate(owner):
    if kind == -2:
        lake_id = lake_ids.data[fi].value
        if lake_id > 0:
            lakes[lake_id].add(fi)

ocean_faces = {fi for fi, kind in enumerate(owner) if kind == 0}
coastal_by_continent = defaultdict(set)
for fi, kind in enumerate(owner):
    if kind > 0 and any(n in ocean_faces for n in face_neighbors[fi]):
        coastal_by_continent[kind].add(fi)

reserved_route_faces = set()
river_routes = []

# Approximate spacing of base triangle centers.
steps = [
    (face_centers[j] - face_centers[0]).length
    for j in face_neighbors[0]
]
avg_step = sum(steps) / len(steps)


def face_edge(a, b):
    """The shared pair of ORIGINAL vertex IDs for neighbor faces."""
    shared = set(base_faces[a]) & set(base_faces[b])
    if len(shared) != 2:
        raise ValueError(f'Faces {a} and {b} do not share an edge')
    return tuple(sorted(shared))


def rings_around(start_faces, count):
    out = set(start_faces)
    front = set(start_faces)
    for _ in range(count):
        front = {
            n for fi in front for n in face_neighbors[fi]
        } - out
        out.update(front)
    return out


def dot_angle(a, b):
    d = max(-1.0, min(1.0, a.dot(b)))
    return math.acos(d)


def route_one_lake(lake_faces, continent_id):
    """
    Pick a random coastward bearing, then trace ORIGINAL faces.
    Stop immediately upon entering ANY ocean-adjacent land face.
    Never traverse lake faces, or circle the source lake shore.
    """
    coasts = coastal_by_continent[continent_id]
    if not coasts:
        return None

    lake_neighbors = {
        n for fi in lake_faces for n in face_neighbors[fi]
        if owner[n] == continent_id
    }
    if not lake_neighbors:
        return None

    other_lake_faces = {
        i for i, k in enumerate(owner)
        if k == -2 and i not in lake_faces
    }
    blocked = rings_around(
        other_lake_faces, RIVER_OTHER_LAKE_CLEARANCE
    ) | rings_around(reserved_route_faces, RIVER_PATH_SEPARATION)

    # Source-lake shoreline is allowed ONLY as the first face.
    traversable = {
        fi for fi, kind in enumerate(owner)
        if kind == continent_id and fi not in blocked
    }
    starts = sorted(lake_neighbors & traversable)
    coastal_choices = sorted(coasts & traversable)
    if not starts or not coastal_choices:
        return None

    lake_center = sum((face_centers[f] for f in lake_faces), Vector())
    lake_center.normalize()
    ref = Vector((0, 0, 1)) if abs(lake_center.z) < .9 else Vector((0, 1, 0))
    east = ref.cross(lake_center).normalized()
    north = lake_center.cross(east).normalized()

    for _attempt in range(RIVER_ROUTE_ATTEMPTS):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        bearing = east * math.cos(angle) + north * math.sin(angle)

        # Depart from the side of the lake facing this bearing.
        start = max(starts, key=lambda f: face_centers[f].dot(bearing))
        start_vec = face_centers[start].normalized()

        # Candidate coast must lie generally along this bearing.
        def coast_score(f):
            direction = face_centers[f].normalized()
            tangent = direction - lake_center * direction.dot(lake_center)
            align = tangent.normalized().dot(bearing) if tangent.length > 1e-9 else -1
            return 1.0 - align + 0.07 * dot_angle(start_vec, direction) + rng.uniform(0, .1)

        goals = sorted(coastal_choices, key=coast_score)[:12]
        if not goals:
            continue
        goal = rng.choice(goals[:min(5, len(goals))])
        goal_vec = face_centers[goal].normalized()
        route_axis = start_vec.cross(goal_vec)
        if route_axis.length < 1e-8:
            continue
        route_axis.normalize()
        total_arc = max(dot_angle(start_vec, goal_vec), 1e-6)
        estimated_steps = total_arc * PLANET_RADIUS / avg_step
        wave_phase = rng.uniform(-math.pi, math.pi)
        noise = [rng.random() for _ in range(base_face_count)]

        # Stay off the lake rim after leaving the chosen start.
        allowed = traversable - (lake_neighbors - {start})
        distance = {start: 0.0}
        previous = {}
        heap = [(0.0, start)]
        finished = None
        visited = set()

        while heap:
            _, current = heapq.heappop(heap)
            if current in visited:
                continue
            visited.add(current)

            # First coast touched: stop, even if it isn't our goal.
            if current in coasts:
                finished = current
                break

            curr_goal_angle = dot_angle(face_centers[current].normalized(), goal_vec)
            curr_lake_angle = dot_angle(face_centers[current].normalized(), lake_center)

            for nb in sorted(face_neighbors[current]):
                if nb not in allowed or nb in visited:
                    continue

                direction = face_centers[nb].normalized()
                nb_goal_angle = dot_angle(direction, goal_vec)
                nb_lake_angle = dot_angle(direction, lake_center)

                # Force departure from the source lake; thereafter
                # permit reversals (with a soft penalty).
                if current == start and nb_lake_angle <= curr_lake_angle:
                    continue

                # Cross-track distance from the great-circle course.
                cross_track = math.asin(max(-1.0, min(1.0, direction.dot(route_axis))))
                arc_progress = dot_angle(start_vec, direction) / total_arc
                progress = max(0.0, min(1.0, arc_progress))
                # Offset returns toward zero near lake and coastline.
                desired = (
                    RIVER_MEANDER_AMPLITUDE * avg_step
                    * math.sin(wave_phase + 2 * math.pi * estimated_steps * progress / RIVER_MEANDER_PERIOD)
                    * math.sin(math.pi * progress)
                )
                side_error = abs(cross_track * PLANET_RADIUS - desired) / avg_step
                reverse = max(0.0, nb_goal_angle - curr_goal_angle) * PLANET_RADIUS / avg_step

                step_cost = (
                    1.0
                    + RIVER_MEANDER_PULL * side_error
                    + RIVER_REVERSE_PENALTY * reverse
                    + RIVER_RANDOMNESS * noise[nb]
                )
                new_distance = distance[current] + step_cost
                if new_distance < distance.get(nb, float('inf')):
                    distance[nb] = new_distance
                    previous[nb] = current
                    # Target heuristic steers the route but is not
                    # a hard constraint; we still stop at ANY coast.
                    h = 0.65 * nb_goal_angle * PLANET_RADIUS / avg_step
                    heapq.heappush(heap, (new_distance + h, nb))

        if finished is None:
            continue

        path = [finished]
        while path[-1] != start:
            path.append(previous[path[-1]])
        path.reverse()
        if len(path) != len(set(path)):
            continue

        # Locate the exact shoreline contacts, without entering water.
        lake_contacts = sorted(n for n in face_neighbors[start] if n in lake_faces)
        ocean_contacts = sorted(n for n in face_neighbors[finished] if n in ocean_faces)
        if not lake_contacts or not ocean_contacts:
            continue

        return path, lake_contacts[0], ocean_contacts[0]

    return None


# -----------------------------
# FIRST PLAN ALL ROUTES ON SUB-5 CELLS
# -----------------------------
for lake_id in sorted(lakes):
    if rng.random() > RIVER_CHANCE_PER_LAKE:
        continue
    source_lake = lakes[lake_id]
    cid = continent_ids.data[next(iter(source_lake))].value
    result = route_one_lake(source_lake, cid)
    if result is None:
        print(f'Lake {lake_id}: no valid river path')
        continue

    path, lake_contact, ocean_contact = result
    river_id = len(river_routes) + 1
    river_routes.append((river_id, lake_id, path, lake_contact, ocean_contact))
    reserved_route_faces.update(path)
    print(f'Lake {lake_id}: river {river_id}, {len(path)} original tiles')


# -----------------------------
# PICK WATER QUARTERS OF EACH PARENT CELL
# -----------------------------
# A one-cut original triangle contains three vertex-corner
# triangles and one central triangle. The narrowest river
# crosses a cell through ONE corner triangle, when possible.
# When it must switch which side of the tile it follows,
# the central face provides the short connector.

wet_corners = defaultdict(set)  # parent face ID -> original vertex IDs
wet_centers = set()             # parent face IDs
river_on_parent = {}            # parent face ID -> river ID
cut_edges = set()

for rid, lake_id, path, lake_contact, ocean_contact in river_routes:
    # One boundary edge entering/exiting each parent tile.
    borders = [face_edge(path[0], lake_contact)]
    borders += [face_edge(a, b) for a, b in zip(path, path[1:])]
    borders += [face_edge(path[-1], ocean_contact)]

    # Dynamic programming: pick a single endpoint of each crossed
    # edge. Matching endpoints through a tile costs one blue child;
    # changing endpoints costs three blue children. The sinusoidal
    # bias encourages subtle side-to-side meandering.
    dp = {v: (0.0, [v]) for v in borders[0]}
    phase = rng.uniform(0, 2 * math.pi)

    for i, parent in enumerate(path):
        nxt_dp = {}
        normal = face_centers[parent].normalized()
        last_dir = face_centers[path[max(0, i-1)]]
        next_dir = face_centers[path[min(len(path)-1, i+1)]]
        forward = next_dir - last_dir
        forward -= normal * forward.dot(normal)
        side = normal.cross(forward).normalized() if forward.length > 1e-9 else Vector((0, 0, 0))
        desired_side = math.sin(phase + 2 * math.pi * i / RIVER_SIDE_WAVE_PERIOD)
        for exit_vertex in borders[i+1]:
            best = None
            for entry_vertex, (cost, chosen) in dp.items():
                side_signal = (
                    (base_vertices[exit_vertex] - face_centers[parent]).dot(side)
                    / max(avg_step, 1e-9)
                )
                transition = 0.0 if entry_vertex == exit_vertex else RIVER_CORNER_SWITCH_COST
                side_cost = RIVER_SIDE_WAVE_BIAS * (1.0 - desired_side * side_signal)
                proposed = cost + transition + side_cost + rng.uniform(0, 0.025)
                if best is None or proposed < best[0]:
                    best = (proposed, chosen + [exit_vertex])
            nxt_dp[exit_vertex] = best
        dp = nxt_dp

    choice = min(dp.values(), key=lambda item: item[0])[1]
    assert len(choice) == len(borders)

    for i, fi in enumerate(path):
        entry, leave = choice[i], choice[i+1]
        assert entry in base_faces[fi] and leave in base_faces[fi]
        wet_corners[fi].update((entry, leave))
        if entry != leave:
            wet_centers.add(fi)
        river_on_parent[fi] = rid
        a, b, c = base_faces[fi]
        cut_edges.update((tuple(sorted((a,b))),
                          tuple(sorted((b,c))),
                          tuple(sorted((c,a)))))


# -----------------------------
# CREATE SHARED MIDSIDE VERTICES
# -----------------------------
# River parent faces are subdivided ONCE into four triangles.
# Neighbors only receive boundary midpoint vertices. Lake and
# ocean faces remain SINGLE POLYGONS (sometimes n-gons).

render_verts = list(base_vertices)
midpoints = {}
for a, b in sorted(cut_edges):
    midpoint = (base_vertices[a] + base_vertices[b]) * 0.5
    midpoint.normalize()
    midpoint *= PLANET_RADIUS
    midpoints[(a,b)] = len(render_verts)
    render_verts.append(midpoint)


def edge_mid(a, b):
    return midpoints.get(tuple(sorted((a,b))))

render_faces = []
render_materials = []
render_parents = []
render_river_ids = []
render_types = []
render_smooth = []


def emit(vertices, parent, rid=0):
    if len(vertices) < 3:
        raise ValueError(f'Degenerate face in parent cell {parent}')
    render_faces.append(tuple(vertices))
    render_materials.append(river_mat_index if rid else base_materials[parent])
    render_parents.append(parent)
    render_river_ids.append(rid)
    terrain = 4 if rid else (0 if owner[parent] == 0 else
              2 if owner[parent] == -1 else 3 if owner[parent] == -2 else 1)
    render_types.append(terrain)
    render_smooth.append(False if rid else base_smooth[parent])


for fi, (a,b,c) in enumerate(base_faces):
    ab, bc, ca = edge_mid(a,b), edge_mid(b,c), edge_mid(c,a)
    if fi in river_on_parent:
        rid = river_on_parent[fi]
        if None in (ab, bc, ca):
            raise ValueError('River parent face missing midpoint')
        for verts, corner in (
            ((a,ab,ca), a),
            ((b,bc,ab), b),
            ((c,ca,bc), c),
            ((ab,bc,ca), None),
        ):
            water = (fi in wet_centers) if corner is None else (corner in wet_corners[fi])
            emit(verts, fi, rid if water else 0)
    else:
        # Unaltered land/lake/ocean face, with matching midpoint(s)
        # on shared edges; no additional face-center subdivisions.
        boundary = [a]
        if ab is not None: boundary.append(ab)
        boundary.append(b)
        if bc is not None: boundary.append(bc)
        boundary.append(c)
        if ca is not None: boundary.append(ca)
        emit(boundary, fi)


# -----------------------------
# BUILD RENDER MESH + RESTORE IDS
# -----------------------------
render_mesh = bpy.data.meshes.new('PlanetMeshWithRivers')
render_mesh.from_pydata(render_verts, [], render_faces)
render_mesh.update()

for material in base_mesh.materials:
    render_mesh.materials.append(material)
for i, face in enumerate(render_mesh.polygons):
    face.material_index = render_materials[i]
    face.use_smooth = render_smooth[i]

for name in ('continent_id', 'lake_id', 'bay_id'):
    source = base_mesh.attributes.get(name)
    if source is None:
        continue
    attr = render_mesh.attributes.new(name=name, type='INT', domain='FACE')
    for i, parent in enumerate(render_parents):
        attr.data[i].value = source.data[parent].value

for name, values in (
    ('parent_cell_id', render_parents),
    ('river_id', render_river_ids),
    ('terrain_type', render_types),
):
    attr = render_mesh.attributes.new(name=name, type='INT', domain='FACE')
    for i, value in enumerate(values):
        attr.data[i].value = value

planet.data = render_mesh
mesh = render_mesh
planet['river_count'] = len(river_routes)
print('Rivers generated:', len(river_routes))
print('Original tactical cells:', base_face_count)
print('Final mesh polygons:', len(render_mesh.polygons))
print('Lake faces remain unsubdivided (except shoreline midpoints).')
# END OF RIVER

# VOLCANO


# ============================================================
# VOLCANO GENERATION
# One flat volcano made from six original Sub-5 triangles.
# Paste AFTER river generation. No extrusion yet.
# ============================================================

import bpy
from collections import defaultdict

# ==========================================
# VOLCANO SETTINGS
# ==========================================

# Two cuts per edge produce 9 triangles per original face
VOLCANO_CUTS = 2

# Additional grassland rings around the volcano
VOLCANO_COAST_CLEARANCE = 1

VOLCANO_ROCK_COLOR = (0.22, 0.20, 0.20, 1.0)
VOLCANO_LAVA_COLOR = (0.80, 0.08, 0.035, 1.0)

VOLCANO_TERRAIN_CODE = 5

mesh = planet.data


# ==========================================
# CHECK FOR EXISTING VOLCANO
# ==========================================

existing_volcano = mesh.attributes.get("volcano_id")

if existing_volcano and any(
    d.value > 0 for d in existing_volcano.data
):
    print("This planet already has a volcano.")

else:

    old_vertices = [
        v.co.copy() for v in mesh.vertices
    ]

    old_faces = [
        tuple(face.vertices)
        for face in mesh.polygons
    ]

    old_materials = [
        face.material_index
        for face in mesh.polygons
    ]

    old_smooth = [
        face.use_smooth
        for face in mesh.polygons
    ]

    # Preserve existing face attributes
    retained_fields = (
        "continent_id",
        "lake_id",
        "bay_id",
        "river_id",
        "terrain_type",
        "parent_cell_id"
    )

    old_attrs = {}

    for name in retained_fields:
        attr = mesh.attributes.get(name)

        if attr is not None:
            old_attrs[name] = [
                d.value for d in attr.data
            ]

    # ==========================================
    # FIND SUITABLE VOLCANO LOCATION
    # ==========================================

    incident = [
        [] for _ in old_vertices
    ]

    edges_to_faces = defaultdict(list)

    for fi, verts in enumerate(old_faces):

        for v in verts:
            incident[v].append(fi)

        for a, b in zip(
            verts,
            verts[1:] + verts[:1]
        ):
            edge = tuple(sorted((a, b)))
            edges_to_faces[edge].append(fi)

    neighbors = [
        set() for _ in old_faces
    ]

    for matching in edges_to_faces.values():
        for a in matching:
            neighbors[a].update(
                b for b in matching if b != a
            )

    def is_grass(fi, cid=None):

        if len(old_faces[fi]) != 3:
            return False

        cont_ids = old_attrs.get("continent_id")

        if cont_ids is None or cont_ids[fi] <= 0:
            return False

        if cid is not None and cont_ids[fi] != cid:
            return False

        for field in (
            "river_id",
            "lake_id",
            "bay_id"
        ):
            if field in old_attrs:
                if old_attrs[field][fi] != 0:
                    return False

        if "terrain_type" in old_attrs:
            if old_attrs["terrain_type"][fi] != 1:
                return False

        return True

    candidates = []

    parent_ids = old_attrs.get("parent_cell_id")

    for center_vertex, six_faces in enumerate(incident):

        if len(six_faces) != 6:
            continue

        cid = old_attrs.get(
            "continent_id",
            [0] * len(old_faces)
        )[six_faces[0]]

        if cid <= 0:
            continue

        if not all(
            is_grass(fi, cid)
            for fi in six_faces
        ):
            continue

        if parent_ids:
            if len({
                parent_ids[fi]
                for fi in six_faces
            }) != 6:
                continue

        # Check surrounding grassland
        expanded = set(six_faces)
        frontier = set(six_faces)

        for _ in range(VOLCANO_COAST_CLEARANCE):

            frontier = {
                nb
                for fi in frontier
                for nb in neighbors[fi]
            } - expanded

            expanded.update(frontier)

        
        # The volcano footprint itself must be grass,
        # but surrounding tiles may include rivers or lakes.
        # Only ocean and polar ice are forbidden.

        if not all(
            old_attrs["terrain_type"][fi] not in (0, 2)
            for fi in expanded
        ):
            continue


        candidates.append((
            center_vertex,
            set(six_faces),
            cid
        ))

    if not candidates:

        print(
            "No suitable six-triangle volcano site."
        )

    else:

        center_vertex, volcano_faces, continent_id = (
            rng.choice(candidates)
        )

        segment_count = VOLCANO_CUTS + 1

        if segment_count < 2:
            raise ValueError(
                "VOLCANO_CUTS must be at least 1"
            )

        # ==========================================
        # VOLCANO MATERIALS
        # ==========================================

        def volcano_material(name, color):

            mat = bpy.data.materials.get(name)

            if mat is None:
                mat = bpy.data.materials.new(name)

            mat.diffuse_color = color
            mat.use_nodes = True

            bsdf = mat.node_tree.nodes.get(
                "Principled BSDF"
            )

            if bsdf:
                bsdf.inputs[
                    "Base Color"
                ].default_value = color

            return mat

        rock = volcano_material(
            "Volcano Rock",
            VOLCANO_ROCK_COLOR
        )

        lava = volcano_material(
            "Volcano Lava",
            VOLCANO_LAVA_COLOR
        )

        all_materials = list(mesh.materials)

        rock_index = len(all_materials)
        all_materials.append(rock)

        lava_index = len(all_materials)
        all_materials.append(lava)

        # ==========================================
        # SUBDIVIDE VOLCANO FOOTPRINT
        # ==========================================

        new_vertices = list(old_vertices)

        cut_edges = {
            tuple(sorted((a, b)))
            for fi in volcano_faces
            for a, b in zip(
                old_faces[fi],
                old_faces[fi][1:] + old_faces[fi][:1]
            )
        }

        edge_samples = {}

        # Create shared edge vertices
        for a, b in sorted(cut_edges):

            ids = []

            for k in range(1, segment_count):

                t = k / segment_count

                point = old_vertices[a].lerp(
                    old_vertices[b], t
                )

                radius = (
                    old_vertices[a].length * (1 - t)
                    + old_vertices[b].length * t
                )

                point.normalize()
                point *= radius

                ids.append(len(new_vertices))
                new_vertices.append(point)

            edge_samples[(a, b)] = ids

        def edge_points(a, b):

            key = tuple(sorted((a, b)))
            points = edge_samples.get(key, [])

            if (a, b) == key:
                return points

            return list(reversed(points))

        # Create the triangular subdivision grid
        inner_points = {}

        def grid_point(fi, a, b, c, i, j):

            n = segment_count

            if i == 0 and j == 0:
                return a

            if i == n and j == 0:
                return b

            if i == 0 and j == n:
                return c

            if j == 0:
                return edge_points(a, b)[i - 1]

            if i == 0:
                return edge_points(a, c)[j - 1]

            if i + j == n:
                return edge_points(b, c)[j - 1]

            key = (fi, i, j)

            if key not in inner_points:

                weights = (
                    n - i - j,
                    i,
                    j
                )

                point = sum(
                    (
                        old_vertices[v] * w
                        for v, w in zip(
                            (a, b, c),
                            weights
                        )
                    ),
                    old_vertices[a] * 0.0
                ) / n

                radius = sum(
                    old_vertices[v].length * w
                    for v, w in zip(
                        (a, b, c),
                        weights
                    )
                ) / n

                point.normalize()
                point *= radius

                inner_points[key] = len(new_vertices)
                new_vertices.append(point)

            return inner_points[key]

        # ==========================================
        # CREATE NEW FACES
        # ==========================================

        new_faces = []
        source_faces = []
        new_materials = []
        new_smooth = []
        volcano_parts = []

        def emit(vertices, parent, part=0):

            new_faces.append(tuple(vertices))
            source_faces.append(parent)

            new_materials.append(
                lava_index if part == 2
                else rock_index if part == 1
                else old_materials[parent]
            )

            new_smooth.append(
                False if part
                else old_smooth[parent]
            )

            volcano_parts.append(part)

        for fi, verts in enumerate(old_faces):

            if fi in volcano_faces:

                a, b, c = verts
                n = segment_count

                for i in range(n):

                    for j in range(n - i):

                        lower = (
                            grid_point(
                                fi, a, b, c, i, j
                            ),
                            grid_point(
                                fi, a, b, c, i + 1, j
                            ),
                            grid_point(
                                fi, a, b, c, i, j + 1
                            )
                        )

                        # Six small triangles touching
                        # the central vertex become lava
                        part = (
                            2 if center_vertex in lower
                            else 1
                        )

                        emit(lower, fi, part)

                        if i + j < n - 1:

                            upper = (
                                grid_point(
                                    fi, a, b, c,
                                    i + 1, j
                                ),
                                grid_point(
                                    fi, a, b, c,
                                    i + 1, j + 1
                                ),
                                grid_point(
                                    fi, a, b, c,
                                    i, j + 1
                                )
                            )

                            part = (
                                2 if center_vertex in upper
                                else 1
                            )

                            emit(upper, fi, part)

            else:

                # Neighboring faces retain their
                # original area, with matching
                # boundary vertices added.
                boundary = []

                for a, b in zip(
                    verts,
                    verts[1:] + verts[:1]
                ):

                    boundary.append(a)
                    boundary.extend(
                        edge_points(a, b)
                    )

                emit(boundary, fi)

        # ==========================================
        # REBUILD RENDER MESH
        # ==========================================

        rebuilt = bpy.data.meshes.new(
            "PlanetMeshWithVolcano"
        )

        rebuilt.from_pydata(
            new_vertices,
            [],
            new_faces
        )

        rebuilt.update()

        for material in all_materials:
            rebuilt.materials.append(material)

        for fi, poly in enumerate(rebuilt.polygons):

            poly.material_index = new_materials[fi]
            poly.use_smooth = new_smooth[fi]

        # Preserve existing IDs
        for name, values in old_attrs.items():

            attr = rebuilt.attributes.new(
                name=name,
                type="INT",
                domain="FACE"
            )

            for fi, parent in enumerate(source_faces):

                value = values[parent]

                if (
                    name == "terrain_type"
                    and parent in volcano_faces
                ):
                    value = VOLCANO_TERRAIN_CODE

                attr.data[fi].value = value

        # ==========================================
        # VOLCANO ATTRIBUTES
        # ==========================================

        for name, values in (
            (
                "volcano_id",
                [
                    1 if part else 0
                    for part in volcano_parts
                ]
            ),
            (
                "volcano_part",
                volcano_parts
            )
        ):

            attr = rebuilt.attributes.new(
                name=name,
                type="INT",
                domain="FACE"
            )

            for fi, value in enumerate(values):
                attr.data[fi].value = value

        # ==========================================
        # VOLCANO MARKER
        # ==========================================

        marker = bpy.data.objects.new(
            "Volcano_01", None
        )

        parent_collection = (
            planet.users_collection[0]
            if planet.users_collection
            else bpy.context.scene.collection
        )

        parent_collection.objects.link(marker)

        marker.parent = planet

        marker.location = (
            old_vertices[center_vertex].copy()
        )

        marker.empty_display_type = "SPHERE"
        marker.empty_display_size = 0.22

        marker["volcano_id"] = 1
        marker["continent_id"] = continent_id
        marker["original_center_vertex"] = (
            center_vertex
        )
        marker["subdivision_cuts"] = VOLCANO_CUTS

        # ==========================================
        # FINISH
        # ==========================================

        planet.data = rebuilt
        mesh = rebuilt

        planet["volcano_count"] = 1

        crater_count = sum(
            part == 2 for part in volcano_parts
        )

        print(
            "Volcano generated on continent",
            continent_id
        )

        print(
            "Original footprint:",
            "6 Sub-5 tactical triangles"
        )

        print(
            "New footprint faces:",
            sum(bool(p) for p in volcano_parts)
        )

        print(
            "Central red crater triangles:",
            crater_count
        )

        print(
            "Final render faces:",
            len(rebuilt.polygons)
        )


# END OF VOLCANO

# START OF MOUNTAIN


# ============================================================
# MOUNTAIN RANGES — flat colors and topology only
# Paste AFTER volcano generation.
# Requires planet, rng, owner, face_neighbors, face_centers.
# ============================================================

import bpy
import math
from collections import defaultdict

# ==========================================
# MOUNTAIN SETTINGS
# ==========================================


# Probability of one mountain range per continent
# 0.0 = 0%, 1.0 = 100%
MOUNTAIN_RANGE_CHANCE = 0.60

# Number of mountains in each range
MOUNTAIN_MIN = 6
MOUNTAIN_MAX = 12

# 1 = mountains cannot directly border ocean
MOUNTAIN_OCEAN_CLEARANCE = 1

# Controls how the mountain range curves
MOUNTAIN_BEND_PERIOD = 7.0
MOUNTAIN_BEND_STRENGTH = 0.45
MOUNTAIN_PATH_RANDOMNESS = 0.30
MOUNTAIN_PLACEMENT_ATTEMPTS = 200

# Fraction of distance from the base to summit
# where snow begins. 0.55 gives smaller snow caps.
MOUNTAIN_SNOWLINE = 0.55

MOUNTAIN_ROCK_COLOR = (0.47, 0.46, 0.46, 1.0)
MOUNTAIN_SNOW_COLOR = (0.89, 0.91, 0.93, 1.0)

MOUNTAIN_TERRAIN_CODE = 6

assert 0.0 < MOUNTAIN_SNOWLINE < 1.0

old_mesh = planet.data

if old_mesh.attributes.get("mountain_id") is not None:
    raise RuntimeError(
        "Mountains already exist. Rerun the full generator."
    )

parent_attr = old_mesh.attributes.get("parent_cell_id")
terrain_attr = old_mesh.attributes.get("terrain_type")

if parent_attr is None or terrain_attr is None:
    raise RuntimeError(
        "Run the river and volcano sections first."
    )

# ==========================================
# IDENTIFY ORIGINAL TACTICAL CELLS
# ==========================================

# Existing render polygons may be subdivided.
# Group them by their original Sub-5 parent cell.

render_by_parent = defaultdict(list)

for poly in old_mesh.polygons:
    parent = parent_attr.data[poly.index].value
    render_by_parent[parent].append(poly.index)


def mountain_site_ok(parent):
    """Check whether an original tile can be a mountain."""

    if owner[parent] <= 0:
        return False

    render_ids = render_by_parent.get(parent, ())

    if not render_ids:
        return False

    # The tile itself must be entirely ordinary land.
    if any(
        terrain_attr.data[i].value != 1
        for i in render_ids
    ):
        return False

    # Exclude ocean and ice within the clearance rings.
    # Lakes and rivers ARE allowed nearby.
    examined = {parent}
    frontier = {parent}

    for _ in range(MOUNTAIN_OCEAN_CLEARANCE):

        frontier = {
            n
            for f in frontier
            for n in face_neighbors[f]
        } - examined

        examined.update(frontier)

    if any(owner[i] in (0, -1) for i in examined):
        return False

    return True


# ==========================================
# FIND CELL BOUNDARIES
# ==========================================

def parent_boundary(face_ids):
    """
    Find the outside boundary of one original cell.

    This works even if earlier river operations
    introduced extra vertices along its edges.
    """

    edges = defaultdict(list)

    for fi in face_ids:

        verts = tuple(old_mesh.polygons[fi].vertices)

        for a, b in zip(
            verts,
            verts[1:] + verts[:1]
        ):
            edges[tuple(sorted((a, b)))].append((a, b))

    border = [
        pairs[0]
        for pairs in edges.values()
        if len(pairs) == 1
    ]

    if len(border) < 3:
        return None

    next_vertex = {}

    for a, b in border:
        if a in next_vertex:
            return None
        next_vertex[a] = b

    loop = []
    current = border[0][0]

    for _ in range(len(border)):

        if current in loop or current not in next_vertex:
            return None

        loop.append(current)
        current = next_vertex[current]

    if current != loop[0]:
        return None

    return loop


candidate_cells = [
    i for i in range(len(owner))
    if mountain_site_ok(i)
]

candidate_set = set(candidate_cells)

boundaries = {}

for cell in candidate_cells:

    loop = parent_boundary(render_by_parent[cell])

    if loop is not None:
        boundaries[cell] = loop

candidate_set.intersection_update(boundaries)


# ==========================================
# GENERATE WINDING MOUNTAIN RANGES
# ==========================================


def make_range(length, continent_id):

    # Only select starting cells on this continent
    starts = [
        cell for cell in sorted(candidate_set)
        if owner[cell] == continent_id
    ]

    rng.shuffle(starts)

    for start in starts[:MOUNTAIN_PLACEMENT_ATTEMPTS]:

        continent = owner[start]
        path = [start]

        phase = rng.uniform(0, 2 * math.pi)
        heading = None


        while len(path) < length:

            current = path[-1]
            normal = face_centers[current].normalized()

            options = []

            for next_cell in sorted(face_neighbors[current]):

                if next_cell not in candidate_set:
                    continue

                if owner[next_cell] != continent:
                    continue

                if next_cell in path:
                    continue

                # Avoid folding the range into a blob.
                if sum(
                    n in path
                    for n in face_neighbors[next_cell]
                ) > 1:
                    continue

                movement = (
                    face_centers[next_cell]
                    - face_centers[current]
                )

                # Project the direction onto the sphere
                movement -= normal * movement.dot(normal)

                if movement.length_squared < 1e-12:
                    continue

                movement.normalize()

                if heading is None:

                    score = rng.random()

                else:

                    sideways = normal.cross(heading)

                    bend = (
                        MOUNTAIN_BEND_STRENGTH
                        * math.sin(
                            2 * math.pi * len(path)
                            / MOUNTAIN_BEND_PERIOD
                            + phase
                        )
                    )

                    desired = heading + sideways * bend
                    desired.normalize()

                    score = movement.dot(desired)

                    if score < -0.30:
                        continue

                    score += rng.uniform(
                        -MOUNTAIN_PATH_RANDOMNESS,
                        MOUNTAIN_PATH_RANDOMNESS
                    )

                options.append(
                    (score, next_cell, movement)
                )

            if not options:
                break

            _, chosen, heading = max(
                options,
                key=lambda x: x[0]
            )

            path.append(chosen)

        if len(path) == length:
            return path

    return None



# ==========================================
# GENERATE MOUNTAIN RANGES PER CONTINENT
# ==========================================

ranges = []

# Find all existing continents
continent_ids = sorted({
    cid for cid in owner
    if cid > 0
})

for continent_id in continent_ids:

    # Independent probability for each continent
    if rng.random() >= MOUNTAIN_RANGE_CHANCE:
        print(
            f"Continent {continent_id}: "
            "No mountain range generated."
        )
        continue

    # Choose how many mountains to generate
    target = rng.randint(
        MOUNTAIN_MIN,
        MOUNTAIN_MAX
    )

    # Generate a range on this specific continent
    path = make_range(
        target,
        continent_id
    )

    if path is None:
        print(
            f"Continent {continent_id}: "
            f"Could not fit {target} mountains."
        )
        continue

    ranges.append(path)

    # Prevent future ranges from reusing these cells
    candidate_set.difference_update(path)

    print(
        f"Continent {continent_id}: "
        f"Generated {len(path)} mountains."
    )



# ==========================================
# MATERIALS
# ==========================================

if not ranges:

    print("No mountain ranges could be placed.")

else:

    rock = bpy.data.materials.get("Mountain Rock")

    if rock is None:
        rock = bpy.data.materials.new("Mountain Rock")

    snow = bpy.data.materials.get("Mountain Snow")

    if snow is None:
        snow = bpy.data.materials.new("Mountain Snow")

    for mat, color in (
        (rock, MOUNTAIN_ROCK_COLOR),
        (snow, MOUNTAIN_SNOW_COLOR)
    ):

        mat.diffuse_color = color
        mat.use_nodes = True

        bsdf = mat.node_tree.nodes.get(
            "Principled BSDF"
        )

        if bsdf:
            bsdf.inputs[
                "Base Color"
            ].default_value = color

    material_list = list(old_mesh.materials)

    rock_index = len(material_list)
    material_list.append(rock)

    snow_index = len(material_list)
    material_list.append(snow)

    selected_cells = {}

    for range_id, path in enumerate(ranges, 1):

        for local_id, parent in enumerate(path, 1):

            selected_cells[parent] = (
                range_id,
                local_id
            )


    # ==========================================
    # SAVE ORIGINAL GEOMETRY AND ATTRIBUTES
    # ==========================================

    original_positions = [
        v.co.copy() for v in old_mesh.vertices
    ]

    vertices = list(original_positions)

    old_materials = [
        p.material_index for p in old_mesh.polygons
    ]

    old_smooth = [
        p.use_smooth for p in old_mesh.polygons
    ]

    original_face_attrs = {
        attr.name: [d.value for d in attr.data]
        for attr in old_mesh.attributes
        if attr.domain == "FACE"
        and attr.data_type == "INT"
    }

    out_faces = []
    out_source = []
    out_material = []
    out_smooth = []

    out_mountain_id = []
    out_range_id = []
    out_part = []

    peak_vertex_ids = {}


    def emit(
        verts,
        source,
        material,
        mountain_id=0,
        range_id=0,
        part=0
    ):

        out_faces.append(tuple(verts))
        out_source.append(source)
        out_material.append(material)

        out_smooth.append(
            False if mountain_id
            else old_smooth[source]
        )

        out_mountain_id.append(mountain_id)
        out_range_id.append(range_id)
        out_part.append(part)


    # ==========================================
    # CREATE MOUNTAIN FACES
    # ==========================================

    completed = set()

    for poly in old_mesh.polygons:

        parent = parent_attr.data[poly.index].value

        if parent not in selected_cells:

            emit(
                poly.vertices,
                poly.index,
                old_materials[poly.index]
            )
            continue

        if parent in completed:
            continue

        completed.add(parent)

        ring = boundaries[parent]
        source = render_by_parent[parent][0]

        range_id, local_id = selected_cells[parent]

        mountain_id = (
            (range_id - 1) * MOUNTAIN_MAX
            + local_id
        )

        radius = sum(
            original_positions[v].length
            for v in ring
        ) / len(ring)

        # Summit vertex remains on sphere for now
        peak = (
            face_centers[parent].normalized()
            * radius
        )

        peak_id = len(vertices)
        vertices.append(peak)

        peak_vertex_ids[peak_id] = mountain_id

        # Create ring separating rock from snow
        inner = []

        for v in ring:

            p = original_positions[v].lerp(
                peak,
                MOUNTAIN_SNOWLINE
            )

            p.normalize()
            p *= radius

            inner.append(len(vertices))
            vertices.append(p)

        # Construct mountain surfaces
        for i in range(len(ring)):

            j = (i + 1) % len(ring)

            a, b = ring[i], ring[j]
            ia, ib = inner[i], inner[j]

            # Lower slopes: rock
            emit(
                (a, b, ib),
                source,
                rock_index,
                mountain_id,
                range_id,
                1
            )

            emit(
                (a, ib, ia),
                source,
                rock_index,
                mountain_id,
                range_id,
                1
            )

            # Upper slopes: snow
            emit(
                (ia, ib, peak_id),
                source,
                snow_index,
                mountain_id,
                range_id,
                2
            )


    # ==========================================
    # REBUILD MESH
    # ==========================================

    new_mesh = bpy.data.meshes.new(
        "PlanetMeshWithMountains"
    )

    new_mesh.from_pydata(
        vertices,
        [],
        out_faces
    )

    new_mesh.update()

    for mat in material_list:
        new_mesh.materials.append(mat)

    for i, poly in enumerate(new_mesh.polygons):

        poly.material_index = out_material[i]
        poly.use_smooth = out_smooth[i]

    # Preserve parent IDs, rivers, lakes, volcanoes, etc.
    for name, previous in original_face_attrs.items():

        attr = new_mesh.attributes.new(
            name=name,
            type="INT",
            domain="FACE"
        )

        for i, src in enumerate(out_source):

            value = previous[src]

            if (
                name == "terrain_type"
                and out_mountain_id[i]
            ):
                value = MOUNTAIN_TERRAIN_CODE

            attr.data[i].value = value

    # Record new mountain face attributes
    for name, values in (
        ("mountain_id", out_mountain_id),
        ("mountain_range_id", out_range_id),
        ("mountain_part", out_part)
    ):

        attr = new_mesh.attributes.new(
            name=name,
            type="INT",
            domain="FACE"
        )

        for i, value in enumerate(values):
            attr.data[i].value = value

    # Record exact summit vertices for future extrusion
    peak_attr = new_mesh.attributes.new(
        name="mountain_peak_id",
        type="INT",
        domain="POINT"
    )

    for vid, mountain_id in peak_vertex_ids.items():
        peak_attr.data[vid].value = mountain_id

    planet.data = new_mesh
    mesh = new_mesh


    # ==========================================
    # OUTLINER MARKERS
    # ==========================================

    collection = planet.users_collection[0]

    for range_id, path in enumerate(ranges, 1):

        marker = bpy.data.objects.new(
            f"Mountain_Range_{range_id:02d}",
            None
        )

        collection.objects.link(marker)
        marker.parent = planet

        marker.location = sum(
            (face_centers[cell] for cell in path),
            face_centers[path[0]] * 0.0
        ) / len(path)

        marker.empty_display_type = "PLAIN_AXES"
        marker.empty_display_size = 0.35

        marker["original_cells"] = path
        marker["continent_id"] = owner[path[0]]
        marker["mountain_count"] = len(path)

    planet["mountain_range_count"] = len(ranges)
    planet["mountain_count"] = sum(
        len(path) for path in ranges
    )

    print(
        "Generated",
        planet["mountain_count"],
        "mountains in",
        len(ranges),
        "range(s)."
    )

# PEAK OF MOUNTAIN

# START OF MESA


# ============================================================
# MESA BIOME GENERATION
# Flat terrain colors only — no subdivision or extrusion.
# Paste AFTER mountain generation.
# ============================================================

import bpy

# ==========================================
# MESA SETTINGS
# ==========================================

# Probability weights for 0, 1, or 2 mesa regions
MESA_COUNT_WEIGHTS = {
    0: 0,
    1: 65,
    2: 35
}

# Number of original Sub-5 triangles per mesa
MESA_SIZE_MIN = 6
MESA_SIZE_MAX = 10

# Minimum separation between separate mesa regions,
# measured in rings of original triangles
MESA_SEPARATION = 2

# Higher values make mesa outlines less regular
MESA_RANDOMNESS = 0.85

# Maximum attempts to place each mesa
MESA_PLACEMENT_ATTEMPTS = 150

MESA_COLOR = (0.62, 0.34, 0.19, 1.0)

# Existing terrain codes:
# 0 Ocean, 1 Land, 2 Ice, 3 Lake,
# 4 River, 5 Volcano, 6 Mountain
MESA_TERRAIN_CODE = 7


# ==========================================
# READ CURRENT MESH DATA
# ==========================================

mesa_mesh = planet.data

parent_attr = mesa_mesh.attributes.get(
    "parent_cell_id"
)

terrain_attr = mesa_mesh.attributes.get(
    "terrain_type"
)

continent_attr = mesa_mesh.attributes.get(
    "continent_id"
)

if (
    parent_attr is None
    or terrain_attr is None
    or continent_attr is None
):
    raise RuntimeError(
        "Missing terrain attributes. "
        "Run the earlier generation sections first."
    )

if mesa_mesh.attributes.get("mesa_id") is not None:
    raise RuntimeError(
        "Mesas already exist. Rerun the full generator."
    )


# ==========================================
# FIND AVAILABLE GRASSLAND TILES
# ==========================================

# Group rendered polygons by original tactical cell
render_by_parent = {}

for poly in mesa_mesh.polygons:

    parent = parent_attr.data[poly.index].value

    render_by_parent.setdefault(
        parent, []
    ).append(poly.index)


def mesa_tile_available(parent):
    """Only accept untouched grassland triangles."""

    if parent < 0 or parent >= len(owner):
        return False

    if owner[parent] <= 0:
        return False

    polygons = render_by_parent.get(parent, [])

    # Require one complete, unsubdivided triangle
    if len(polygons) != 1:
        return False

    face_index = polygons[0]
    face = mesa_mesh.polygons[face_index]

    if len(face.vertices) != 3:
        return False

    if terrain_attr.data[face_index].value != 1:
        return False

    if continent_attr.data[face_index].value <= 0:
        return False

    return True


available_tiles = {
    parent
    for parent in range(len(owner))
    if mesa_tile_available(parent)
}


# ==========================================
# GENERATE IRREGULAR MESA SPLOTCH
# ==========================================

def generate_mesa(target_size):
    """
    Grow a compact but irregular cluster
    of connected grassland triangles.
    """

    possible_starts = sorted(available_tiles)
    rng.shuffle(possible_starts)

    for seed in possible_starts[:MESA_PLACEMENT_ATTEMPTS]:

        continent_id = owner[seed]

        region = {seed}

        # Average original tile spacing near the seed
        step_size = sum(
            (
                face_centers[n]
                - face_centers[seed]
            ).length
            for n in face_neighbors[seed]
        ) / len(face_neighbors[seed])

        success = True

        while len(region) < target_size:

            # Find available triangles neighboring
            # the current mesa region
            frontier = {
                n
                for f in region
                for n in face_neighbors[f]
                if n in available_tiles
                and n not in region
                and owner[n] == continent_id
            }

            if not frontier:
                success = False
                break

            # Calculate the region's current center
            center = sum(
                (
                    face_centers[f]
                    for f in region
                ),
                face_centers[seed] * 0.0
            ) / len(region)

            def growth_score(candidate):

                # Favor tiles touching multiple
                # existing mesa triangles
                connections = sum(
                    n in region
                    for n in face_neighbors[candidate]
                )

                # Favor tiles near the center,
                # discouraging very long thin chains
                distance = (
                    face_centers[candidate]
                    - center
                ).length / max(step_size, 0.0001)

                randomness = rng.uniform(
                    -MESA_RANDOMNESS,
                    MESA_RANDOMNESS
                )

                return (
                    connections * 1.8
                    - distance * 0.4
                    + randomness
                )

            chosen = max(
                sorted(frontier),
                key=growth_score
            )

            region.add(chosen)

        if success:
            return region

    return None


# ==========================================
# MESA MATERIAL
# ==========================================

mesa_material = bpy.data.materials.get(
    "Mesa"
)

if mesa_material is None:
    mesa_material = bpy.data.materials.new(
        "Mesa"
    )

mesa_material.diffuse_color = MESA_COLOR
mesa_material.use_nodes = True

bsdf = mesa_material.node_tree.nodes.get(
    "Principled BSDF"
)

if bsdf:
    bsdf.inputs["Base Color"].default_value = (
        MESA_COLOR
    )

mesa_material_index = next(
    (
        i
        for i, material in enumerate(mesa_mesh.materials)
        if material == mesa_material
    ),
    -1
)

if mesa_material_index == -1:
    mesa_mesh.materials.append(mesa_material)
    mesa_material_index = len(mesa_mesh.materials) - 1


# ==========================================
# MESA IDENTIFICATION
# ==========================================

# 0 = Not a mesa
# 1+ = Mesa region ID

mesa_ids = mesa_mesh.attributes.new(
    name="mesa_id",
    type="INT",
    domain="FACE"
)


# ==========================================
# GENERATE MESA REGIONS
# ==========================================

wanted = rng.choices(
    list(MESA_COUNT_WEIGHTS.keys()),
    weights=list(MESA_COUNT_WEIGHTS.values()),
    k=1
)[0]

mesa_regions = []


def exclude_nearby_tiles(region, rings):
    """Reserve surrounding tiles between mesa regions."""

    expanded = set(region)
    frontier = set(region)

    for _ in range(rings):

        frontier = {
            n
            for f in frontier
            for n in face_neighbors[f]
        } - expanded

        expanded.update(frontier)

    available_tiles.difference_update(expanded)


for mesa_number in range(1, wanted + 1):

    target_size = rng.randint(
        MESA_SIZE_MIN,
        MESA_SIZE_MAX
    )

    region = generate_mesa(target_size)

    if region is None:
        print(
            f"Mesa {mesa_number}: "
            "No suitable location found."
        )
        continue

    mesa_id = len(mesa_regions) + 1

    mesa_regions.append(region)

    # Assign the mesa biome to each original tile
    for parent in region:

        for face_index in render_by_parent[parent]:

            mesa_mesh.polygons[
                face_index
            ].material_index = mesa_material_index

            terrain_attr.data[
                face_index
            ].value = MESA_TERRAIN_CODE

            mesa_ids.data[
                face_index
            ].value = mesa_id

    # Prevent separate mesa regions from touching
    exclude_nearby_tiles(
        region,
        MESA_SEPARATION
    )

    # ==========================================
    # OUTLINER MARKER
    # ==========================================

    marker = bpy.data.objects.new(
        f"Mesa_{mesa_id:02d}",
        None
    )

    collection = planet.users_collection[0]
    collection.objects.link(marker)

    marker.parent = planet

    # Position marker near the mesa's center
    marker.location = sum(
        (face_centers[f] for f in region),
        face_centers[next(iter(region))] * 0.0
    ) / len(region)

    marker.empty_display_type = "PLAIN_AXES"
    marker.empty_display_size = 0.3

    marker["mesa_id"] = mesa_id
    marker["continent_id"] = owner[next(iter(region))]
    marker["original_cells"] = sorted(region)
    marker["tile_count"] = len(region)

    print(
        f"Mesa {mesa_id}: "
        f"{len(region)} triangles, "
        f"continent {marker['continent_id']}"
    )


# ==========================================
# FINISH
# ==========================================

planet["mesa_count"] = len(mesa_regions)

mesa_mesh.update()

print(
    f"Generated {len(mesa_regions)} "
    f"mesa region(s)."
)


# END OF MESA

# START OF DRY REGIONS


# ============================================================
# SAVANNA / DESERT BIOME GENERATION
# Large connected regions, no subdivision or extrusion
# Paste AFTER mesa generation
# ============================================================

import bpy
import random
from collections import defaultdict

# ==========================================
# SETTINGS
# ==========================================

# Number of large dry biomes per planet
DRY_BIOME_COUNT_WEIGHTS = {
    1: 50,
    2: 50
}

# Size in original Sub-5 tactical triangles
DRY_BIOME_MIN = 30
DRY_BIOME_MAX = 65

# Minimum continent size for placement
DRY_MIN_CONTINENT_SIZE = 120

# Number of land tiles separating the biome
# from ocean or lake water
DRY_WATER_CLEARANCE = 3

# Separation between separate dry regions
DRY_BIOME_SEPARATION = 3

# Higher values create less regular outlines
DRY_BIOME_RANDOMNESS = 0.55

# Maximum distance from the seed, measured
# approximately in original tile spacings
DRY_MAX_RADIUS = 6.5

# Attempts to place each region
DRY_BIOME_ATTEMPTS = 150

# Probability of savanna vs desert
SAVANNA_CHANCE = 0.50

SAVANNA_COLOR = (0.64, 0.68, 0.23, 1.0)
DESERT_COLOR = (0.80, 0.69, 0.47, 1.0)

SAVANNA_TERRAIN_CODE = 8
DESERT_TERRAIN_CODE = 9


# ==========================================
# CURRENT MESH DATA
# ==========================================

dry_mesh = planet.data

parent_attr = dry_mesh.attributes.get(
    "parent_cell_id"
)

terrain_attr = dry_mesh.attributes.get(
    "terrain_type"
)

if parent_attr is None or terrain_attr is None:
    raise RuntimeError(
        "Missing terrain attributes. "
        "Run earlier generation sections first."
    )

if dry_mesh.attributes.get("dry_biome_id"):
    raise RuntimeError(
        "Dry biomes already exist on this mesh."
    )


# ==========================================
# MATERIALS
# ==========================================

def dry_material(name, color):

    mat = bpy.data.materials.get(name)

    if mat is None:
        mat = bpy.data.materials.new(name)

    mat.diffuse_color = color
    mat.use_nodes = True

    bsdf = mat.node_tree.nodes.get(
        "Principled BSDF"
    )

    if bsdf:
        bsdf.inputs[
            "Base Color"
        ].default_value = color

    materials = list(dry_mesh.materials)

    if mat not in materials:
        dry_mesh.materials.append(mat)
        return len(dry_mesh.materials) - 1

    return materials.index(mat)


savanna_material = dry_material(
    "Savanna", SAVANNA_COLOR
)

desert_material = dry_material(
    "Desert", DESERT_COLOR
)


# ==========================================
# GROUP FACES BY ORIGINAL TACTICAL CELL
# ==========================================

render_by_parent = defaultdict(list)

for poly in dry_mesh.polygons:

    parent = parent_attr.data[poly.index].value

    render_by_parent[parent].append(poly.index)


# ==========================================
# EXCLUDE OCEAN AND LAKE BUFFER ZONES
# ==========================================

water = {
    i for i, kind in enumerate(owner)
    if kind in (0, -2)
}

blocked = set(water)
frontier = set(water)

for _ in range(DRY_WATER_CLEARANCE):

    frontier = {
        n
        for f in frontier
        for n in face_neighbors[f]
    } - blocked

    blocked.update(frontier)


# ==========================================
# FIND AVAILABLE GRASSLAND CELLS
# ==========================================

continent_sizes = defaultdict(int)

for kind in owner:
    if kind > 0:
        continent_sizes[kind] += 1


def available_grass(parent):

    if parent in blocked:
        return False

    cid = owner[parent]

    if cid <= 0:
        return False

    if continent_sizes[cid] < DRY_MIN_CONTINENT_SIZE:
        return False

    polygons = render_by_parent.get(parent, [])

    if not polygons:
        return False

    # Every rendered piece of this tactical cell
    # must still be ordinary grassland.
    return all(
        terrain_attr.data[fi].value == 1
        for fi in polygons
    )


available_tiles = {
    i for i in range(len(owner))
    if available_grass(i)
}


# ==========================================
# GROW ONE IRREGULAR REGION
# ==========================================

def grow_dry_biome(target_size):

    starts = sorted(available_tiles)
    rng.shuffle(starts)

    for seed in starts[:DRY_BIOME_ATTEMPTS]:

        continent_id = owner[seed]
        region = {seed}

        # Approximate local tile spacing
        step_size = sum(
            (face_centers[n] - face_centers[seed]).length
            for n in face_neighbors[seed]
        ) / len(face_neighbors[seed])

        max_distance = DRY_MAX_RADIUS * step_size

        while len(region) < target_size:

            candidates = {
                n
                for f in region
                for n in face_neighbors[f]
                if n in available_tiles
                and n not in region
                and owner[n] == continent_id
            }

            if not candidates:
                break

            center = sum(
                (face_centers[f] for f in region),
                face_centers[seed] * 0.0
            ) / len(region)

            filtered = []

            for candidate in candidates:

                # Hard cap on how far the biome can sprawl
                seed_distance = (
                    face_centers[candidate] - face_centers[seed]
                ).length

                if seed_distance > max_distance:
                    continue

                contacts = sum(
                    n in region
                    for n in face_neighbors[candidate]
                )


                filtered.append((candidate, contacts, seed_distance))

            if not filtered:
                break

            def score(entry):

                candidate, contacts, seed_distance = entry

                center_distance = (
                    face_centers[candidate] - center
                ).length / max(step_size, 0.0001)

                seed_distance = seed_distance / max(step_size, 0.0001)

                noise = rng.uniform(
                    -DRY_BIOME_RANDOMNESS,
                    DRY_BIOME_RANDOMNESS
                )

                # Strongly favor compact filling
                return (
                    contacts * 2.0
                    - center_distance * 0.65
                    - seed_distance * 0.35
                    + noise
                )

            next_tile = max(
                filtered,
                key=score
            )[0]

            region.add(next_tile)

        if len(region) == target_size:
            return region

    return None

# ==========================================
# REGION IDENTIFICATION
# ==========================================

dry_ids = dry_mesh.attributes.new(
    name="dry_biome_id",
    type="INT",
    domain="FACE"
)

# ==========================================
# GENERATE REGIONS
# ==========================================

wanted = rng.choices(
    list(DRY_BIOME_COUNT_WEIGHTS),
    weights=list(DRY_BIOME_COUNT_WEIGHTS.values()),
    k=1
)[0]

dry_regions = []
savanna_count = 0
desert_count = 0

for _ in range(wanted):

    target = rng.randint(
        DRY_BIOME_MIN,
        DRY_BIOME_MAX
    )

    region = grow_dry_biome(target)

    if region is None:
        print(
            f"Could not place dry biome "
            f"of {target} triangles."
        )
        continue

    region_id = len(dry_regions) + 1

    # Coin toss: savanna or desert
    is_savanna = rng.random() < SAVANNA_CHANCE

    if is_savanna:

        biome_name = "Savanna"
        material_index = savanna_material
        terrain_code = SAVANNA_TERRAIN_CODE
        savanna_count += 1

    else:

        biome_name = "Desert"
        material_index = desert_material
        terrain_code = DESERT_TERRAIN_CODE
        desert_count += 1

    dry_regions.append(region)

    # Assign colors and terrain data
    for parent in region:

        for fi in render_by_parent[parent]:

            dry_mesh.polygons[
                fi
            ].material_index = material_index

            terrain_attr.data[
                fi
            ].value = terrain_code

            dry_ids.data[
                fi
            ].value = region_id

    # ==========================================
    # EXCLUDE NEARBY TILES
    # ==========================================

    excluded = set(region)
    frontier = set(region)

    for _ in range(DRY_BIOME_SEPARATION):

        frontier = {
            n
            for f in frontier
            for n in face_neighbors[f]
        } - excluded

        excluded.update(frontier)

    available_tiles.difference_update(excluded)

    # ==========================================
    # OUTLINER MARKER
    # ==========================================

    marker = bpy.data.objects.new(
        f"{biome_name}_{region_id:02d}",
        None
    )

    collection = planet.users_collection[0]
    collection.objects.link(marker)

    marker.parent = planet

    marker.location = sum(
        (face_centers[f] for f in region),
        face_centers[next(iter(region))] * 0.0
    ) / len(region)

    marker.empty_display_type = "PLAIN_AXES"
    marker.empty_display_size = 0.35

    marker["biome"] = biome_name
    marker["region_id"] = region_id
    marker["continent_id"] = owner[next(iter(region))]
    marker["tile_count"] = len(region)
    marker["original_cells"] = sorted(region)

    print(
        f"{biome_name} {region_id}: "
        f"{len(region)} tiles on "
        f"continent {marker['continent_id']}"
    )


# ==========================================
# FINISH
# ==========================================

planet["savanna_count"] = savanna_count
planet["desert_count"] = desert_count
planet["dry_biome_count"] = len(dry_regions)

dry_mesh.update()

print(
    f"Generated {savanna_count} savanna "
    f"and {desert_count} desert region(s)."
)


# END OF DRY REGIONS

# START OF THE INDUSTRIAL AGE

# ============================================================
# CITY / FACTORY DISTRICTS
# One district per continent, chosen from intact 6-tile sites
# Paste AFTER dry biome generation
# ============================================================

import bpy
import math
from collections import defaultdict

# ==========================================
# SETTINGS
# ==========================================

DISTRICT_CUTS = 2   # still correct

CITY_WALL_COLOR = (0.64, 0.05, 0.38, 1.0)        # purple
INDUSTRIAL_WALL_COLOR = (0.72, 0.10, 0.10, 1.0)  # red
DISTRICT_BUILDING_COLOR = (0.03, 0.03, 0.03, 1.0)
DISTRICT_GROUND_COLOR = (0.45, 0.67, 0.45, 1.0)

CITY_TERRAIN_CODE = 10
INDUSTRIAL_TERRAIN_CODE = 11

# Allowed base terrain for the six parent tiles
# 1 = land, 8 = savanna, 9 = desert
DISTRICT_ALLOWED_BASE = {1, 8, 9}

# ==========================================
# MESH / ATTRIBUTE CHECKS
# ==========================================

district_mesh = planet.data

parent_attr = district_mesh.attributes.get("parent_cell_id")
terrain_attr = district_mesh.attributes.get("terrain_type")
continent_attr = district_mesh.attributes.get("continent_id")

if parent_attr is None or terrain_attr is None or continent_attr is None:
    raise RuntimeError(
        "Missing terrain attributes. Run earlier terrain sections first."
    )

if district_mesh.attributes.get("district_id") is not None:
    raise RuntimeError(
        "Districts already exist on this mesh. Rerun the full generator."
    )

# ==========================================
# MATERIALS
# ==========================================

def ensure_district_material(name, color):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)

    mat.diffuse_color = color
    mat.use_nodes = True

    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = color

    mats = list(district_mesh.materials)
    if mat not in mats:
        district_mesh.materials.append(mat)
        return len(district_mesh.materials) - 1

    return mats.index(mat)

city_wall_index = ensure_district_material(
    "City Wall", CITY_WALL_COLOR
)

industrial_wall_index = ensure_district_material(
    "Industrial Wall", INDUSTRIAL_WALL_COLOR
)


district_building_index = ensure_district_material(
    "District Building", DISTRICT_BUILDING_COLOR
)

district_ground_index = ensure_district_material(
    "District Ground", DISTRICT_GROUND_COLOR
)

# ==========================================
# GROUP RENDER FACES BY ORIGINAL CELL
# ==========================================

render_by_parent = defaultdict(list)

for poly in district_mesh.polygons:
    parent = parent_attr.data[poly.index].value
    render_by_parent[parent].append(poly.index)

# ==========================================
# FIND INTACT ORIGINAL TILES
# ==========================================

def intact_parent_ok(parent):
    """
    Districts require intact original tactical triangles:
    exactly one render face, still triangular, and on
    allowed biome ground.
    """

    if owner[parent] <= 0:
        return False

    render_faces = render_by_parent.get(parent, [])
    if len(render_faces) != 1:
        return False

    fi = render_faces[0]
    poly = district_mesh.polygons[fi]

    if len(poly.vertices) != 3:
        return False

    tcode = terrain_attr.data[fi].value
    if tcode not in DISTRICT_ALLOWED_BASE:
        return False

    if continent_attr.data[fi].value <= 0:
        return False

    return True

# Build parent-cell -> original triangle vertices
parent_vertices = {}

for parent, face_ids in render_by_parent.items():
    if len(face_ids) == 1:
        fi = face_ids[0]
        poly = district_mesh.polygons[fi]
        if len(poly.vertices) == 3:
            parent_vertices[parent] = tuple(poly.vertices)

# ==========================================
# FIND 6-TILE SITES SHARING A VERTEX
# ==========================================

incident_parents = defaultdict(list)

for parent, verts in parent_vertices.items():
    if not intact_parent_ok(parent):
        continue

    for v in verts:
        incident_parents[v].append(parent)

# Collect candidate sites by continent
continent_sites = defaultdict(list)

for center_vertex, parents in incident_parents.items():

    if len(parents) != 6:
        continue

    cids = {
        owner[p] for p in parents
    }

    if len(cids) != 1:
        continue

    continent_id = next(iter(cids))
    if continent_id <= 0:
        continue

    if not all(intact_parent_ok(p) for p in parents):
        continue

    continent_sites[continent_id].append(
        (center_vertex, set(parents))
    )

# ==========================================
# CHOOSE ONE DISTRICT PER CONTINENT
# ==========================================

district_sites = []
used_parents = set()

for continent_id in sorted({c for c in owner if c > 0}):

    candidates = list(continent_sites.get(continent_id, []))
    rng.shuffle(candidates)

    chosen = None

    for center_vertex, parents in candidates:

        if parents & used_parents:
            continue

        chosen = (center_vertex, parents)
        break

    if chosen is None:
        print(
            f"Continent {continent_id}: no intact 6-tile district site found."
        )
        continue

    kind = rng.choice(("city", "industrial"))

    district_sites.append({
        "continent_id": continent_id,
        "center_vertex": chosen[0],
        "parents": chosen[1],
        "kind": kind
    })

    used_parents.update(chosen[1])

# ==========================================
# SAVE OLD MESH / ATTRIBUTES
# ==========================================

old_vertices = [v.co.copy() for v in district_mesh.vertices]
old_faces = [tuple(p.vertices) for p in district_mesh.polygons]
old_materials = [p.material_index for p in district_mesh.polygons]
old_smooth = [p.use_smooth for p in district_mesh.polygons]

old_face_attrs = {
    attr.name: [d.value for d in attr.data]
    for attr in district_mesh.attributes
    if attr.domain == "FACE" and attr.data_type == "INT"
}

# parent -> source face index
source_face_for_parent = {
    parent: faces[0]
    for parent, faces in render_by_parent.items()
    if faces
}

# ==========================================
# PREPARE EDGE SUBDIVISION
# ==========================================

segment_count = DISTRICT_CUTS + 1
if segment_count < 2:
    raise ValueError("DISTRICT_CUTS must be at least 1")

selected_parents = set()
for site in district_sites:
    selected_parents.update(site["parents"])

new_vertices = list(old_vertices)

cut_edges = {
    tuple(sorted((a, b)))
    for parent in selected_parents
    for a, b in zip(
        parent_vertices[parent],
        parent_vertices[parent][1:] + parent_vertices[parent][:1]
    )
}

edge_samples = {}

for a, b in sorted(cut_edges):
    ids = []

    for k in range(1, segment_count):
        t = k / segment_count

        p = old_vertices[a].lerp(old_vertices[b], t)
        radius = (
            old_vertices[a].length * (1 - t)
            + old_vertices[b].length * t
        )

        p.normalize()
        p *= radius

        ids.append(len(new_vertices))
        new_vertices.append(p)

    edge_samples[(a, b)] = ids

def edge_points(a, b):
    key = tuple(sorted((a, b)))
    pts = edge_samples.get(key, [])

    if (a, b) == key:
        return pts

    return list(reversed(pts))

inner_points = {}

def grid_point(face_key, a, b, c, i, j):
    """
    Triangular subdivision point for one original parent face.
    a = shared center vertex of the district footprint
    """

    n = segment_count

    if i == 0 and j == 0:
        return a
    if i == n and j == 0:
        return b
    if i == 0 and j == n:
        return c

    if j == 0:
        return edge_points(a, b)[i - 1]

    if i == 0:
        return edge_points(a, c)[j - 1]

    if i + j == n:
        return edge_points(b, c)[j - 1]

    key = (face_key, i, j)

    if key not in inner_points:
        weights = (n - i - j, i, j)

        p = sum(
            (old_vertices[v] * w for v, w in zip((a, b, c), weights)),
            old_vertices[a] * 0.0
        ) / n

        radius = sum(
            old_vertices[v].length * w
            for v, w in zip((a, b, c), weights)
        ) / n

        p.normalize()
        p *= radius

        inner_points[key] = len(new_vertices)
        new_vertices.append(p)

    return inner_points[key]

# ==========================================
# SECTOR ORDER AROUND EACH DISTRICT CENTER
# ==========================================

sector_index = {}

for district_id, site in enumerate(district_sites, 1):

    center_vertex = site["center_vertex"]
    center_pos = old_vertices[center_vertex].copy()
    normal = center_pos.normalized()

    reference = (
        mathutils.Vector((0, 0, 1))
        if abs(normal.z) < 0.9
        else mathutils.Vector((0, 1, 0))
    )

    axis_x = reference.cross(normal).normalized()
    axis_y = normal.cross(axis_x).normalized()

    ordering = []

    for parent in site["parents"]:
        source_fi = source_face_for_parent[parent]
        center = district_mesh.polygons[source_fi].center.copy()

        offset = center - center_pos
        x = offset.dot(axis_x)
        y = offset.dot(axis_y)

        angle = math.atan2(y, x)
        ordering.append((angle, parent))

    ordering.sort()

    for idx, (_, parent) in enumerate(ordering):
        sector_index[parent] = idx

# ==========================================
# OUTPUT FACE DATA
# ==========================================

out_faces = []
out_source = []
out_materials = []
out_smooth = []

out_district_id = []
out_district_kind = []
out_district_part = []

# district_kind codes
# 0 none, 1 city, 2 factory
# district_part codes
# 0 none, 1 wall, 2 building, 3 ground

def emit(verts, source, material, did=0, kind=0, part=0):
    out_faces.append(tuple(verts))
    out_source.append(source)
    out_materials.append(material)
    out_smooth.append(False if did else old_smooth[source])

    out_district_id.append(did)
    out_district_kind.append(kind)
    out_district_part.append(part)

# Lookup parent -> district metadata
parent_to_district = {}

for district_id, site in enumerate(district_sites, 1):
    kind_code = 1 if site["kind"] == "city" else 2
    terrain_code = CITY_TERRAIN_CODE if kind_code == 1 else INDUSTRIAL_TERRAIN_CODE

    for parent in site["parents"]:
        parent_to_district[parent] = {
            "district_id": district_id,
            "kind_code": kind_code,
            "terrain_code": terrain_code,
            "kind_name": site["kind"],
            "center_vertex": site["center_vertex"]
        }

# ==========================================
# DISTRICT PATTERNS
# ==========================================

# For segment_count = 3:
# lower triangles = L(i,j)
# upper triangles = U(i,j)

# This outer strip gives the uninterrupted hex ring.
OUTER_WALL_KEYS = {
    ("L", 0, 2),
    ("L", 1, 1),
    ("L", 2, 0),
}

def city_building_keys(sector):
    """
    The CITY now uses the old factory-style pattern,
    because you liked that one better.

    This gives alternating interior black shapes,
    with a more 'developed district' look.
    """
    if sector % 2 == 0:
        return {
            ("L", 1, 0),
            ("U", 1, 0),
        }
    else:
        return {
            ("L", 0, 1),
            ("U", 0, 1),
        }

def industrial_building_keys(sector):
    """
    The INDUSTRIAL district gets:
    - uninterrupted outer wall
    - 3 larger black blocks
    - 3 smaller black triangles

    The tan pieces from your handmade example
    are extrusion sidewalls, so we do NOT draw
    them yet.
    """
    if sector % 2 == 0:
        # Large block
        return {
            ("L", 1, 0),
            ("U", 1, 0),
        }
    else:
        # Small smokestack cap triangle
        return {
            ("L", 0, 1),
        }
# ==========================================
# REBUILD MESH
# ==========================================

completed_parents = set()

for poly_index, verts in enumerate(old_faces):

    parent = parent_attr.data[poly_index].value

    if parent not in selected_parents:
        # Keep face, but insert shared boundary vertices if needed
        boundary = []

        for a, b in zip(verts, verts[1:] + verts[:1]):
            boundary.append(a)
            boundary.extend(edge_points(a, b))

        emit(boundary, poly_index, old_materials[poly_index])
        continue

    # Only rebuild once per selected parent
    if parent in completed_parents:
        continue

    completed_parents.add(parent)

    meta = parent_to_district[parent]
    district_id = meta["district_id"]
    kind_code = meta["kind_code"]
    center_vertex = meta["center_vertex"]
    sector = sector_index[parent]

    source = source_face_for_parent[parent]
    tri = list(parent_vertices[parent])

    # reorder so 'a' is the shared center vertex
    if tri[0] == center_vertex:
        a, b, c = tri
    elif tri[1] == center_vertex:
        a, b, c = tri[1], tri[2], tri[0]
    elif tri[2] == center_vertex:
        a, b, c = tri[2], tri[0], tri[1]
    else:
        raise RuntimeError("District parent does not contain center vertex.")

    n = segment_count

    for i in range(n):
        for j in range(n - i):

            # Lower triangle
            lower = (
                grid_point(parent, a, b, c, i, j),
                grid_point(parent, a, b, c, i + 1, j),
                grid_point(parent, a, b, c, i, j + 1),
            )

            lkey = ("L", i, j)

            if kind_code == 1:  # city
                if ukey in OUTER_WALL_KEYS:
                    material = city_wall_index
                    part = 1
                elif ukey in city_building_keys(sector):
                    material = district_building_index
                    part = 2
                else:
                    material = district_ground_index
                    part = 3
            else:  # industrial
                if ukey in OUTER_WALL_KEYS:
                    material = industrial_wall_index
                    part = 1
                elif ukey in industrial_building_keys(sector):
                    material = district_building_index
                    part = 2
                else:
                    material = district_ground_index
                    part = 3

            emit(lower, source, material, district_id, kind_code, part)

            # Upper triangle
            if i + j < n - 1:

                upper = (
                    grid_point(parent, a, b, c, i + 1, j),
                    grid_point(parent, a, b, c, i + 1, j + 1),
                    grid_point(parent, a, b, c, i, j + 1),
                )

                ukey = ("U", i, j)

                if kind_code == 1:  # city
                    if ukey in CITY_WALL_KEYS:
                        material = city_wall_index
                        part = 1
                    elif ukey in CITY_BUILDING_KEYS:
                        material = district_building_index
                        part = 2
                    else:
                        material = district_ground_index
                        part = 3
                else:  # factory
                    if ukey in FACTORY_WALL_KEYS:
                        material = factory_wall_index
                        part = 1
                    elif ukey in factory_building_keys(sector):
                        material = district_building_index
                        part = 2
                    else:
                        material = district_ground_index
                        part = 3

                emit(upper, source, material, district_id, kind_code, part)

# ==========================================
# CREATE FINAL MESH
# ==========================================

rebuilt = bpy.data.meshes.new("PlanetMeshWithDistricts")
rebuilt.from_pydata(new_vertices, [], out_faces)
rebuilt.update()

for mat in district_mesh.materials:
    rebuilt.materials.append(mat)

for i, poly in enumerate(rebuilt.polygons):
    poly.material_index = out_materials[i]
    poly.use_smooth = out_smooth[i]

# Preserve old face attributes, but overwrite terrain_type
# on district faces
for name, values in old_face_attrs.items():

    attr = rebuilt.attributes.new(
        name=name,
        type="INT",
        domain="FACE"
    )

    for i, source in enumerate(out_source):
        value = values[source]

        if name == "terrain_type" and out_district_id[i]:
            if out_district_kind[i] == 1:
                value = CITY_TERRAIN_CODE
            elif out_district_kind[i] == 2:
                value = INDUSTRIAL_TERRAIN_CODE

        attr.data[i].value = value

# New district attributes
for name, values in (
    ("district_id", out_district_id),
    ("district_kind", out_district_kind),
    ("district_part", out_district_part),
):

    attr = rebuilt.attributes.new(
        name=name,
        type="INT",
        domain="FACE"
    )

    for i, value in enumerate(values):
        attr.data[i].value = value

planet.data = rebuilt
mesh = rebuilt

# ==========================================
# OUTLINER MARKERS
# ==========================================

collection = planet.users_collection[0]
city_count = 0
industrial_count = 0

for district_id, site in enumerate(district_sites, 1):

    kind = site["kind"]

    if kind == "city":
        city_count += 1
        marker_name = f"City_{district_id:02d}"
    else:
        industrial_count += 1
        marker_name = f"Industrial_{district_id:02d}"

    marker = bpy.data.objects.new(marker_name, None)
    collection.objects.link(marker)
    marker.parent = planet

    marker.location = old_vertices[site["center_vertex"]].copy()

    marker.empty_display_type = "PLAIN_AXES"
    marker.empty_display_size = 0.30

    marker["district_id"] = district_id
    marker["district_kind"] = kind
    marker["continent_id"] = site["continent_id"]
    marker["original_cells"] = sorted(site["parents"])

planet["district_count"] = len(district_sites)
planet["city_count"] = city_count
planet["industrial_count"] = industrial_count

# optional compatibility with earlier naming
planet["factory_count"] = industrial_count

print(
    f"Generated {len(district_sites)} districts "
    f"({city_count} city, {industrial_count} industrial)."
)

# END OF THE INDUSTRIAL AGE

print("Planet generation complete.")
print("Requested continents:", continent_count)
print("Generated continents:", planet["continent_count"])
print("North ice size:", round(north_size, 2))
print("South ice size:", round(south_size, 2))
