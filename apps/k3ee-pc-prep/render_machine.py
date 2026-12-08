"""Bake the machine sprites with Blender. Blender is only used to create the art."""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import bpy
from mathutils import Vector

OUT = Path(sys.argv[-1]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
random.seed(81)


def material(name, low, high, *, metal=.5, rough=.4, grain=(90, 90, 90), bump=.12):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = rough
    coords = nodes.new("ShaderNodeTexCoord")
    scale = nodes.new("ShaderNodeVectorMath")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = grain
    links.new(coords.outputs["Object"], scale.inputs[0])
    details = nodes.new("ShaderNodeTexNoise")
    details.inputs["Scale"].default_value = 1
    details.inputs["Detail"].default_value = 3.7
    details.inputs["Roughness"].default_value = .68
    links.new(scale.outputs[0], details.inputs["Vector"])
    weather = nodes.new("ShaderNodeTexNoise")
    weather.inputs["Scale"].default_value = 5
    weather.inputs["Detail"].default_value = 2.7
    links.new(coords.outputs["Object"], weather.inputs["Vector"])
    mix = nodes.new("ShaderNodeMixRGB")
    mix.blend_type = "MULTIPLY"
    mix.inputs[0].default_value = .62
    links.new(details.outputs["Fac"], mix.inputs[1])
    links.new(weather.outputs["Fac"], mix.inputs[2])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = .12
    ramp.color_ramp.elements[0].color = (*low, 1)
    ramp.color_ramp.elements[1].position = .57
    ramp.color_ramp.elements[1].color = (*high, 1)
    links.new(mix.outputs[0], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    relief = nodes.new("ShaderNodeBump")
    relief.inputs["Strength"].default_value = bump
    relief.inputs["Distance"].default_value = .020
    links.new(details.outputs["Fac"], relief.inputs["Height"])
    links.new(relief.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    global CAST, STEEL, RAIL, DARK, BRONZE, PAINT, TUBE, KEY
    CAST = material("Oil stained cast iron", (.024, .027, .028), (.123, .128, .12), metal=.45, rough=.52,
                    grain=(74, 74, 74), bump=.35)
    STEEL = material("Worn machined steel", (.11, .12, .13), (.69, .68, .61), metal=.83, rough=.29,
                     grain=(15, 230, 108), bump=.18)
    RAIL = material("Polished guide tracks", (.23, .23, .24), (.75, .72, .62), metal=.88, rough=.25,
                    grain=(7, 270, 210), bump=.15)
    DARK = material("Black nitrided steel", (.004, .006, .008), (.042, .046, .048), metal=.56, rough=.43)
    BRONZE = material("Tarnished phosphor bronze", (.12, .058, .033), (.42, .245, .11), metal=.78, rough=.38,
                      grain=(55, 65, 100), bump=.18)
    PAINT = material("Aged safety-orange paint", (.30, .08, .025), (.67, .21, .064), metal=.18, rough=.48)
    TUBE = material("Coolant hose", (.015, .06, .085), (.032, .22, .35), metal=.20, rough=.37)
    KEY = material("Ceramic label insert", (.14, .15, .14), (.52, .52, .45), metal=.12, rough=.61)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 20
    sc.cycles.use_denoising = True
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "AgX"
    sc.world.color = (.20, .20, .20)
    light((-3.0, -4.1, 7.7), (0, 0, 0), 1100, 5.0, (1.0, .92, .78), 2.2)
    light((4.3, 2.0, 5.7), (0, 0, 0), 1000, 4.6, (.77, .87, 1.0), 1.2)
    light((-2.8, 4.6, 3.4), (0, 0, 0), 650, 3.4, (1.0, .83, .67), 1.0)


def light(pos, target, energy, width, color, length):
    data = bpy.data.lights.new("Softbox", "AREA")
    data.shape = "RECTANGLE"
    data.energy, data.size, data.size_y, data.color = energy, width, length, color
    obj = bpy.data.objects.new("Softbox", data)
    bpy.context.collection.objects.link(obj)
    obj.location = pos
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def finish(obj, mat, edge=0, smooth=False):
    obj.data.materials.append(mat)
    if edge:
        bevel = obj.modifiers.new("Shaped edges", "BEVEL")
        bevel.width, bevel.segments = edge, 3
        obj.modifiers.new("Face normals", "WEIGHTED_NORMAL")
    if smooth:
        for poly in obj.data.polygons:
            poly.use_smooth = True
    return obj


def box(pos, size, mat, edge=.025):
    bpy.ops.mesh.primitive_cube_add(size=1, location=pos)
    obj = bpy.context.object
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(obj, mat, edge)


def cylinder(pos, radius, height, mat, vertices=96, edge=.025):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=height, location=pos)
    return finish(bpy.context.object, mat, edge, smooth=vertices > 8)


def ring(pos, inner, outer, height, mat, edge=.025):
    verts, faces = [], []
    count = 112
    for z, radius in ((-height / 2, inner), (-height / 2, outer), (height / 2, outer), (height / 2, inner)):
        for i in range(count):
            angle = math.tau * i / count
            verts.append((radius * math.cos(angle), radius * math.sin(angle), z))
    for layer in range(4):
        a, b = count * layer, count * ((layer + 1) % 4)
        for i in range(count):
            j = (i + 1) % count
            faces.append((a + j, a + i, b + i, b + j))
    mesh = bpy.data.meshes.new("Machined annulus")
    mesh.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new("Machined annulus", mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = pos
    return finish(obj, mat, edge, True)


def bolt(x, y, z, radius=.074):
    cylinder((x, y, z - .012), radius * 1.32, .031, DARK, vertices=22, edge=.011)
    cylinder((x, y, z + .016), radius, .062, STEEL, vertices=6, edge=.011)
    cylinder((x, y, z + .047), radius * .47, .003, DARK, vertices=6, edge=0)


def tube(points, thickness, mat):
    curve = bpy.data.curves.new("Coolant conduit", "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = thickness
    curve.bevel_resolution = 4
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(len(points) - 1)
    for vertex, pos in zip(spline.bezier_points, points):
        vertex.co = pos
        vertex.handle_left_type = vertex.handle_right_type = "AUTO"
    obj = bpy.data.objects.new("Coolant conduit", curve)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)


def camera(center=(0, 0, 0), size=10.4):
    sc = bpy.context.scene
    data = bpy.data.cameras.new("Assembly camera")
    data.type = "ORTHO"
    data.ortho_scale = size
    cam = bpy.data.objects.new("Assembly camera", data)
    bpy.context.collection.objects.link(cam)
    cam.location = Vector(center) + Vector((0, -2.4, 14))
    cam.rotation_euler = (Vector(center) - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.camera = cam


def render(name, width, height, transparent=False):
    sc = bpy.context.scene
    sc.render.film_transparent = transparent
    sc.render.resolution_x, sc.render.resolution_y = width, height
    sc.render.filepath = str(OUT / f"{name}.png")
    bpy.ops.render.render(write_still=True)


def bench():
    scene()
    for direction in (-145, -35, 35, 145):
        angle = math.radians(direction)
        for side in (-.21, .21):
            x = 2.67 * math.cos(angle) - side * math.sin(angle)
            y = 2.67 * math.sin(angle) + side * math.cos(angle)
            rail = box((x, y, -.056), (2.29, .12, .14), CAST, .025)
            rail.rotation_euler.z = angle
            track = box((x, y, .019), (2.19, .046, .024), STEEL, .01)
            track.rotation_euler.z = angle
    tube([(-1.55, -.84, .12), (-1.94, -.76, .11), (-2.23, -.38, .1), (-2.48, -.73, .07)], .082, TUBE)
    tube([(1.55, .76, .11), (1.96, .59, .12), (2.22, .36, .11), (2.51, .78, .086)], .070, DARK)
    for x, y in [(-2.28, -.42), (2.22, .37)]:
        box((x, y, .065), (.21, .21, .20), CAST, .037)
        box((x, y, .171), (.12, .134, .030), PAINT, .012)
    cylinder((0, 0, .11), 2.07, .43, CAST, edge=.10)
    cylinder((0, 0, .31), 1.96, .187, DARK, edge=.033)
    ring((0, 0, .41), 1.62, 1.94, .16, STEEL, .038)
    ring((0, 0, .477), 1.585, 1.648, .10, BRONZE, .017)
    ring((0, 0, .425), 1.404, 1.573, .16, CAST, .027)
    ring((0, 0, .484), 1.34, 1.425, .069, RAIL, .013)
    cylinder((0, 0, .322), 1.37, .16, DARK)
    cylinder((0, 0, .411), 1.21, .061, CAST)
    for i in range(24):
        angle = i * math.tau / 24
        loc = (1.79 * math.cos(angle), 1.79 * math.sin(angle))
        bolt(*loc, .517, .055)
    for i in range(48):
        angle = i * math.tau / 48
        loc = (1.505 * math.cos(angle), 1.505 * math.sin(angle))
        notch = box((*loc, .517), (.09 if i % 6 else .14, .026, .014), STEEL, .006)
        notch.rotation_euler.z = angle
    camera((0, 0, .12), 10.25)
    render("bench", 1050, 900, True)


def wing():
    scene()
    box((1.32, 0, .04), (2.56, .80, .22), CAST, .113)
    box((1.32, 0, .16), (2.61, .71, .16), STEEL, .052)
    box((1.37, 0, .255), (1.96, .45, .072), DARK, .052)
    box((1.37, 0, .289), (1.72, .35, .041), CAST, .045)
    box((1.74, 0, .321), (.90, .285, .039), KEY, .023)
    for y in (-.345, .345):
        box((1.21, y, .271), (2.10, .116, .115), STEEL, .032)
        box((1.12, y, .333), (1.82, .027, .025), RAIL, .012)
        for x in (.20, .58, 2.25):
            bolt(x, y, .34, .045)
    box((2.52, 0, .215), (.32, .85, .29), CAST, .051)
    box((2.67, 0, .252), (.076, .50, .13), RAIL, .019)
    box((2.716, 0, .254), (.029, .365, .066), DARK, .013)
    box((2.41, 0, .371), (.11, .36, .036), PAINT, .019)
    for i in range(8):
        box((.78 + i * .062, 0, .321), (.016, .22, .012), RAIL, .004)
    camera((1.38, 0, .165), 3.08)
    render("wing", 460, 460, True)


def core():
    scene()
    sc = bpy.context.scene
    sc.cycles.samples = 9
    rings = [ring((0, 0, 0), size - .087, size, .14, mat, .016)
             for size, mat in ((1.24, STEEL), (1.045, BRONZE), (.891, STEEL))]
    for i, ring_obj in enumerate(rings):
        radius = (1.195, 1.002, .848)[i]
        for j in range(10):
            angle = j * math.tau / 10
            lug = box((radius * math.cos(angle), radius * math.sin(angle), .074), (.078, .138, .06), RAIL, .018)
            lug.rotation_euler.z = angle
            lug.parent = ring_obj
    cylinder((0, 0, -.17), .57, .31, CAST, vertices=24, edge=.052)
    ring((0, 0, .055), .285, .542, .15, RAIL, .028)
    ring((0, 0, .144), .22, .33, .064, BRONZE, .014)
    cylinder((0, 0, .102), .223, .16, DARK, vertices=12)
    for j in range(6):
        d = math.tau * j / 6
        bolt(.461 * math.cos(d), .461 * math.sin(d), .145, .053)
    camera((0, 0, .03), 2.9)
    for i in range(24):
        angle = math.tau * i / 24
        for j, obj in enumerate(rings):
            obj.rotation_euler = (0.73 * math.sin(angle + j), 0.78 * math.cos(angle - j * .9), j * .79)
        render(f"core-{i:02}", 290, 290, True)


def remote_body(extra: float, target: str, pixel_height: int):
    scene()
    box((0, 0, -.27), (5.6, 2.14 + extra, .36), DARK, .15)
    box((0, 0, -.04), (5.45, 2.05 + extra, .24), CAST, .14)
    box((0, -.06, .095), (5.15, 1.75 + extra, .06), DARK, .105)
    box((0, -.06, .123), (4.91, 1.58 + extra, .035), CAST, .091)
    for x in (-2.57, 2.57):
        for y in (-.73 - extra / 2, .72 + extra / 2):
            bolt(x, y, .099, .065)
    for x in (-2.43, 2.43):
        box((x, .25, .13), (.033, 1.05 + extra, .014), STEEL, .008)
    camera((0, 0, -.036), 5.68)
    render(target, 600, pixel_height)


def remote():
    remote_body(0, "remote", 232)


def remote_expansion():
    # Preserve the corner radii and camera scale. Only the length of the housing changes.
    distance_per_row = (5.68 * 232 / 600) / (158 * math.cos(math.atan2(2.4, 14)))
    for index in range(1, 13):
        delta = round(245 * index / 12)
        remote_body(delta * distance_per_row, f"remote-expansion-{index:02}", round(232 * (158 + delta) / 158))


parts = sys.argv[sys.argv.index("--") + 1:-1] if "--" in sys.argv else []
for bake in (bench, wing, core, remote, remote_expansion):
    if not parts or bake.__name__ in parts:
        bake()
