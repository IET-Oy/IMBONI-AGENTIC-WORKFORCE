"""Renders the room behind the glass. It is our own picture: no photo or outside model is used.

    uv venv -p 3.13 room && uv pip install -p room/bin/python bpy==5.3.1
    room/bin/python scripts/scenery/room.py evening out.png 2400 256
"""

import math
import random
import sys

import bpy

TIME, OUT, WIDTH, SAMPLES = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
EVENING = TIME == "evening"
random.seed(7)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
nodes_of = lambda m: (m.node_tree.nodes, m.node_tree.links)  # noqa: E731


def srgb(code: str) -> tuple[float, float, float, float]:
    part = [int(code[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return (*[c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in part], 1.0)


def material(name, color, rough=0.6, metal=0.0, second=None, scale=(1, 1, 1), detail=4.0, bump=0.0, noise=6.0, coat=0.0):
    """One surface. With a second colour it gets a grain, stretched by `scale`."""
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    nodes, links = nodes_of(made)
    face = nodes["Principled BSDF"]
    face.inputs["Base Color"].default_value = srgb(color)
    face.inputs["Roughness"].default_value = rough
    face.inputs["Metallic"].default_value = metal
    face.inputs["Coat Weight"].default_value = coat
    if second or bump:
        place = nodes.new("ShaderNodeTexCoord")
        stretch = nodes.new("ShaderNodeMapping")
        stretch.inputs["Scale"].default_value = scale
        grain = nodes.new("ShaderNodeTexNoise")
        grain.inputs["Scale"].default_value = noise
        grain.inputs["Detail"].default_value = detail
        links.new(place.outputs["Object"], stretch.inputs[0])
        links.new(stretch.outputs[0], grain.inputs["Vector"])
        if second:
            ramp = nodes.new("ShaderNodeValToRGB")
            ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.35, 0.68
            ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = srgb(color), srgb(second)
            links.new(grain.outputs[0], ramp.inputs[0])
            links.new(ramp.outputs[0], face.inputs["Base Color"])
        if bump:
            raised = nodes.new("ShaderNodeBump")
            raised.inputs["Strength"].default_value = bump
            raised.inputs["Distance"].default_value = 0.02
            links.new(grain.outputs[0], raised.inputs["Height"])
            links.new(raised.outputs[0], face.inputs["Normal"])
    return made


def glow(name, color, strength):
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    face = made.node_tree.nodes["Principled BSDF"]
    face.inputs["Base Color"].default_value = srgb("#000000")
    face.inputs["Emission Color"].default_value = srgb(color)
    face.inputs["Emission Strength"].default_value = strength
    return made


def finish(item, made, smooth=False, round_by=0.0):
    item.data.materials.append(made)
    if round_by:
        edge = item.modifiers.new("edge", "BEVEL")
        edge.width, edge.segments = round_by, 5
    if smooth or round_by:
        for face in item.data.polygons:
            face.use_smooth = True
    return item


def box(x, y, z, w, d, h, made, round_by=0.0, turn=0.0):
    """A block that stands on z, with x and y at its middle."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, z + h / 2), rotation=(0, 0, turn))
    item = bpy.context.object
    item.scale = (w, d, h)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(item, made, round_by=round_by)


def rod(x, y, z, r, h, made, tilt=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, location=(x, y, z + h / 2), rotation=tilt, vertices=48)
    return finish(bpy.context.object, made, smooth=True)


def ball(x, y, z, r, made, stretch=(1, 1, 1)):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=(x, y, z), segments=48, ring_count=24)
    item = bpy.context.object
    item.scale = stretch
    return finish(item, made, smooth=True)


def mesh(name, points, faces, made, smooth=True):
    data = bpy.data.meshes.new(name)
    data.from_pydata(points, [], faces)
    item = bpy.data.objects.new(name, data)
    scene.collection.objects.link(item)
    return finish(item, made, smooth=smooth)


def turned(x, y, z, outline, made):
    """A vase: an outline of (radius, height) turned around."""
    steps = 48
    points = [(x + r * math.cos(a), y + r * math.sin(a), z + h) for r, h in outline for a in (2 * math.pi * i / steps for i in range(steps))]
    faces = [(j * steps + i, j * steps + (i + 1) % steps, (j + 1) * steps + (i + 1) % steps, (j + 1) * steps + i) for j in range(len(outline) - 1) for i in range(steps)]
    return mesh("vase", points, faces, made)


def light(kind, at, color, power, size=0.3, aim=None, angle=60.0):
    data = bpy.data.lights.new(kind, kind)
    data.color, data.energy = srgb(color)[:3], power
    if kind == "AREA":
        data.shape, data.size, data.size_y = "RECTANGLE", *(size if isinstance(size, tuple) else (size, size))
    elif kind == "SPOT":
        data.spot_size, data.spot_blend, data.shadow_soft_size = math.radians(angle), 0.9, 0.08
    elif kind == "SUN":
        data.angle = math.radians(2.0)
    else:
        data.shadow_soft_size = size
    item = bpy.data.objects.new(kind, data)
    item.location = at
    if aim:
        from mathutils import Vector

        item.rotation_euler = (Vector(aim) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(item)
    return item


# Surfaces.
walnut = material("walnut", "#4a2f1e", 0.42, second="#7d5534", scale=(14, 14, 0.9), noise=2.2, detail=8, bump=0.12)
oak = material("oak", "#6b4a31", 0.32, second="#94704c", scale=(0.7, 9, 9), noise=1.8, detail=8, bump=0.05, coat=0.25)
plaster = material("plaster", "#8a7f78" if EVENING else "#d9d4cd", 0.9, bump=0.15, noise=30)
dark = material("dark", "#1c1b1d", 0.45, metal=0.6)
linen = material("linen", "#8d8178", 0.95, second="#a3968b", noise=160, detail=2, bump=0.5)
teal = material("teal", "#1f5a5c", 0.9, second="#2a6d6d", noise=140, detail=2, bump=0.5)
violet = material("violet", "#4b4378", 0.9, second="#5a5189", noise=140, detail=2, bump=0.5)
wool = material("wool", "#7d7068", 1.0, second="#9a8b80", noise=70, detail=6, bump=0.9)
stone = material("stone", "#2b2a2f", 0.22, second="#4a474e", noise=3, detail=10)
clay = material("clay", "#b3694a", 0.7, bump=0.2, noise=40)
cream = material("cream", "#d8cbb8", 0.65, bump=0.15, noise=30)
leaf = material("leaf", "#1d4a2c", 0.42, second="#37703f", noise=5)
paint = material("paint", "#24476b", 0.75, second="#d9d0c4", scale=(0.9, 1, 1.7), noise=1.7, detail=12, bump=1.0)

# The room: floor, ceiling, right side and the wall with walnut slats.
box(0, 0, -0.1, 16, 16, 0.1, oak)
box(0, 0, 3.5, 16, 16, 0.1, plaster)
box(6.6, 0, 0, 0.1, 16, 3.5, plaster)
box(4.3, 4.15, 0, 4.6, 0.1, 3.5, dark)
for i in range(66):
    box(2.04 + i * 0.07, 4.06, 0, 0.045, 0.08, 3.5, walnut)

# The windows.
box(-3, 4.1, 0, 10, 0.16, 0.12, dark)
box(-3, 4.1, 3.3, 10, 0.16, 0.2, dark)
for x in (-6.2, -4.2, -2.1, 0.0, 1.98):
    box(x, 4.1, 0, 0.09, 0.16, 3.5, dark)
box(-3, 4.1, 2.55, 10, 0.1, 0.05, dark)
for i in range(26):
    rod(-6.7 + i * 0.05, 3.75 + 0.05 * math.sin(i * 1.7), 0, 0.045, 3.45, linen)

# Outside: the sky, hills and a town whose windows are lit in the evening.
sky = bpy.data.materials.new("sky")
sky.use_nodes = True
nodes, links = nodes_of(sky)
nodes.clear()
place, split, ramp, shine, end = (nodes.new(f"ShaderNode{n}") for n in ("TexCoord", "SeparateXYZ", "ValToRGB", "Emission", "OutputMaterial"))
stops = [(0.0, "#e9a27c"), (0.18, "#d99aa5"), (0.36, "#8f8fc9"), (0.62, "#4d6db3"), (1.0, "#243f7d")] if EVENING else [(0.0, "#f2ead9"), (0.2, "#cfe3f0"), (0.55, "#93bfe6"), (1.0, "#5e96d6")]
while len(ramp.color_ramp.elements) < len(stops):
    ramp.color_ramp.elements.new(0.5)
for element, (at, color) in zip(ramp.color_ramp.elements, stops, strict=True):
    element.position, element.color = at, srgb(color)
shine.inputs["Strength"].default_value = 1.1 if EVENING else 3.4
links.new(place.outputs["Generated"], split.inputs[0])
links.new(split.outputs["Z"], ramp.inputs[0])
links.new(ramp.outputs[0], shine.inputs[0])
links.new(shine.outputs[0], end.inputs[0])
box(-8, 90, -2, 220, 0.1, 46, sky)


def ridge(y, base, size, seed, made):
    height = lambda x: base + size * (0.6 * math.sin(x * 0.05 + seed) + 0.3 * math.sin(x * 0.13 + seed * 2) + 0.1 * math.sin(x * 0.41 + seed * 5))  # noqa: E731
    xs = [-120 + i * 1.5 for i in range(150)]
    count = len(xs)
    mesh("ridge", [(x, y, -8) for x in xs] + [(x, y, height(x)) for x in xs], [(i, i + 1, count + i + 1, count + i) for i in range(count - 1)], made)


hills = ["#5c6aa3", "#3a4674", "#202a49"] if EVENING else ["#9fb9d3", "#7599a8", "#4f7768"]
for (y, base, size, seed), color in zip([(82, 7.5, 3.0, 1.0), (66, 4.0, 2.2, 2.4), (50, 1.0, 1.4, 4.1)], hills, strict=True):
    ridge(y, base, size, seed, glow(f"hill{y}", color, 0.55 if EVENING else 2.2))
walls = glow("walls", "#1a2140" if EVENING else "#b9c3cc", 0.4 if EVENING else 1.6)
lamps = [glow(f"lamp{i}", c, 5.0 if EVENING else 0.0) for i, c in enumerate(["#ffc27a", "#ffe1ad", "#9fd8ff"])]
town: dict[str, tuple[list, list, object]] = {"walls": ([], [], walls)} | {m.name: ([], [], m) for m in lamps}


def block(name, x, y, z, w, d, h):
    points, faces, _ = town[name]
    first = len(points)
    points += [(x + a * w / 2, y + b * d / 2, z + c * h) for c in (0, 1) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    faces += [tuple(first + k for k in face) for face in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7))]


for _ in range(110):
    x, y = random.uniform(-58, 22), random.uniform(32, 48)
    tall = random.uniform(0.6, 2.4) * (2.1 if random.random() < 0.14 else 1)
    wide = random.uniform(0.8, 2.0)
    block("walls", x, y, -12, wide, 1, 11.5 + tall)
    if EVENING:
        for _ in range(int(3 + tall * 4)):
            block(random.choice(lamps).name, x + random.uniform(-0.4, 0.4) * wide, y - 0.55, random.uniform(-2.2, tall - 0.75), 0.07, 0.05, 0.1)
for name, (points, faces, made) in town.items():
    if points:
        mesh(name, points, faces, made, smooth=False)

# The seat by the window.
box(-3.4, 2.1, 0.12, 3.6, 1.15, 0.32, linen, 0.09)
box(-3.4, 2.62, 0.3, 3.6, 0.3, 0.62, linen, 0.12)
for side in (-5.1, -1.7):
    box(side, 2.1, 0.12, 0.28, 1.15, 0.56, linen, 0.1)
for x in (-4.35, -3.4, -2.45):
    box(x, 2.0, 0.42, 0.92, 0.95, 0.2, linen, 0.08)
for x, made, turn in ((-4.7, teal, 0.3), (-4.25, violet, -0.2), (-2.15, teal, -0.35)):
    pillow = box(x, 2.32, 0.6, 0.5, 0.17, 0.48, made, 0.08, turn)
    pillow.rotation_euler.x = -0.3
box(-0.9, 0.5, 0.001, 5.4, 3.6, 0.025, wool, 0.01)

# A low table with things people leave on it.
box(-0.9, 0.35, 0.34, 1.9, 0.95, 0.06, stone, 0.02)
for x, y in ((-1.7, 0.0), (-0.1, 0.0), (-1.7, 0.7), (-0.1, 0.7)):
    rod(x, y, 0.02, 0.022, 0.33, dark)
for i, made in enumerate((teal, cream, clay)):
    box(-1.35, 0.4, 0.4 + i * 0.035, 0.42 - i * 0.03, 0.3, 0.032, made, 0.004, 0.2 - i * 0.12)
turned(-0.45, 0.45, 0.4, [(0, 0), (0.1, 0), (0.16, 0.06), (0.17, 0.12), (0.155, 0.12), (0.14, 0.06), (0, 0.03)], cream)

# The console, the painting and its light.
box(4.1, 3.72, 0.42, 3.4, 0.5, 0.42, walnut, 0.01)
box(4.1, 3.72, 0.84, 3.46, 0.54, 0.035, stone, 0.008)
turned(2.85, 3.7, 0.875, [(0, 0), (0.1, 0), (0.19, 0.14), (0.17, 0.3), (0.07, 0.4), (0.06, 0.5), (0.08, 0.53), (0.065, 0.53), (0, 0.4)], clay)
turned(3.25, 3.62, 0.875, [(0, 0), (0.13, 0), (0.17, 0.1), (0.13, 0.22), (0.1, 0.24), (0, 0.2)], cream)
for i, made in enumerate((violet, cream, teal, dark, clay, cream)):
    box(5.0 + i * 0.062, 3.72, 0.875, 0.05, 0.22, 0.27 + 0.03 * (i % 3), made, 0.003)
box(3.9, 3.98, 1.5, 2.9, 0.05, 1.75, dark, 0.005)
box(3.9, 3.95, 1.54, 2.82, 0.03, 1.67, paint)

# A standing lamp with a paper shade.
lit = 9.0 if EVENING else 1.4
rod(1.25, 3.2, 0, 0.17, 0.03, dark)
rod(1.25, 3.2, 0, 0.014, 1.55, dark)
rod(1.25, 3.2, 1.48, 0.22, 0.34, glow("shade", "#ffca8a", lit * 0.36))
ball(5.75, 3.6, 1.02, 0.14, glow("globe", "#ffd6a0", lit * 0.7))


def plant(x, y, tall, count, seed):
    pick = random.Random(seed)
    turned(x, y, 0, [(0, 0), (0.2, 0), (0.27, 0.42), (0.25, 0.42), (0, 0.38)], cream)
    for i in range(count):
        a, reach, up = i * 2.4 + pick.random(), pick.uniform(0.35, 0.95), tall * pick.uniform(0.55, 1.0)
        wide = pick.uniform(0.07, 0.13)
        points, faces = [], []
        for step in range(13):
            t = step / 12
            r, z = reach * t**1.5, 0.38 + up * (t - 0.42 * t**3)
            half = wide * math.sin(math.pi * min(1, max(0.02, (t - 0.25) / 0.75))) if t > 0.25 else 0.008
            for side in (-1, 0, 1):
                points.append((x + r * math.cos(a) - side * half * math.sin(a), y + r * math.sin(a) + side * half * math.cos(a), z - (0.03 if side == 0 else 0)))
        for step in range(12):
            for side in (0, 1):
                k = step * 3 + side
                faces.append((k, k + 1, k + 4, k + 3))
        mesh("leaf", points, faces, leaf)


box(4.3, 3.97, 3.4, 4.6, 0.05, 0.03, glow("strip", "#ffbf80", 14.0 if EVENING else 2.0))
plant(4.15, 1.3, 2.1, 40, 3)
plant(-4.3, -0.2, 1.2, 26, 9)

# Light. The evening is warm lamps against a blue window, the day comes from outside.
if EVENING:
    light("AREA", (-2.2, 3.9, 1.9), "#a9b4ff", 55, (8, 3), aim=(-0.5, -3, 0.6))
    for x in (3.3, 4.9):
        light("SPOT", (x, 2.9, 3.4), "#ffb673", 190, aim=(x, 4.0, 1.7), angle=62)
    light("POINT", (1.25, 3.2, 1.65), "#ffb267", 55, 0.2)
    light("SPOT", (-3.4, 0.6, 3.4), "#ffbe85", 120, aim=(-3.4, 2.2, 0.3), angle=70)
    light("SPOT", (4.4, -0.3, 3.4), "#ffb673", 110, aim=(4.9, 0.6, 0.6), angle=75)
    light("AREA", (0, -4.5, 3.3), "#ffd0a6", 70, (6, 2), aim=(0, 2, 0.4))
else:
    light("SUN", (-12, 20, 14), "#fff0d8", 4.5, aim=(1.5, -2, 0))
    light("AREA", (-2.2, 3.9, 1.9), "#dcebff", 420, (8, 3), aim=(0, -4, 0.8))
    light("AREA", (0, -4.5, 3.3), "#fff6ea", 300, (8, 3), aim=(0, 3, 1.0))
world = bpy.data.worlds.new("air")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = srgb("#4a4a70" if EVENING else "#dfe8f2")
world.node_tree.nodes["Background"].inputs[1].default_value = 0.1 if EVENING else 0.6
scene.world = world

# The camera focuses on the glass in front of the room, so the room is a little soft.
eye = bpy.data.cameras.new("eye")
eye.lens, eye.dof.use_dof, eye.dof.focus_distance, eye.dof.aperture_fstop = 28, True, 4.2, 1.8
camera = bpy.data.objects.new("eye", eye)
camera.location, camera.rotation_euler = (0.2, -4.6, 1.5), (math.radians(88), 0, 0)
scene.collection.objects.link(camera)
scene.camera = camera

scene.render.engine = "CYCLES"
scene.cycles.samples = SAMPLES
scene.cycles.use_denoising = True
scene.cycles.max_bounces = 8
scene.cycles.sample_clamp_indirect = 6
scene.render.resolution_x, scene.render.resolution_y = WIDTH, round(WIDTH * 10 / 16)
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
scene.view_settings.exposure = 1.25 if EVENING else 0.1
scene.render.filepath = OUT
bpy.ops.render.render(write_still=True)
