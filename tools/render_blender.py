"""Headless Blender renderer for the M1 / M2 .glb bundles (painting-agnostic, $0).

  blender -b --factory-startup --python tools/render_blender.py -- --job <job.json> [--mode clay|skin]
          [--engine eevee|cycles] [--samples 16] [--ao 0.2] [--range a:b] [--out <dir>]   (existing frames are skipped)

job.json = the same frame-list format as tools/video/make_paths.py writes for Godot --video_frames:
  {glb, out, width, height, clay?, sun_az_deg?, sun_alt_deg?, highlight?: {node: "#hex"}, background?,
   frames: [{name, width, height, world_from_camera (row-major 4x4, glTF Y-up), intrinsics {fx, fy, cx, cy}}]}
(--mode overrides job.clay.) Writes <out>/f_0000.png ...

Modes
  clay  every mesh: matte warm-grey clay (roughness 1, specular 0), one sun (job azimuth / altitude, same convention as
        city.gd) + a warm-grey world as sky fill, so eaves, steps and recesses get real occlusion like a competition model.
  skin  every baked mesh: its baseColor texture shown at its painted value (emission, Standard view transform, the
        baked painting already carries its light) multiplied by a subtle ambient-occlusion term (1 - ao * (1 - AO));
        sky dome unshaded; water = flat palette from skin/m2_env.json if present. Lights play no part.
Collision meshes (*_col and the 'colliders' group) never render.

Coordinates: Blender's glTF importer maps glTF (x, y, z) -> Blender (x, -z, y); both use camera-looks-down -Z, up +Y
in camera space, so camera matrix_world = C @ world_from_camera with C the same axis change.
Lens: sensor fit by the larger image side; principal-point offset -> shift_x / shift_y (fraction of the larger side).
"""
import json
import math
import sys
import time
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

C = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"mode": None, "engine": "eevee", "samples": 16, "ao": 0.2, "range": None, "out": None}
    i = 0
    while i < len(a):
        k = a[i].lstrip("-")
        o[k] = a[i + 1]
        i += 2
    return o


def srgb(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c] + [1.0]


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_glb(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    objs = [o for o in bpy.data.objects if o not in before]
    hidden = 0
    for o in objs:
        chain, p = [o.name], o.parent
        while p is not None:
            chain.append(p.name)
            p = p.parent
        if any(n.endswith("_col") or n.split(".")[0] == "colliders" for n in chain):
            o.hide_render = True
            o.hide_viewport = True
            hidden += 1
        elif any(n.split(".")[0] in ("context", "Sky") for n in chain) or o.name.split(".")[0].endswith("_leaves"):
            o.visible_shadow = False   # distant ridges / sky never shade the town; leaf cards cast no black self-shadow
    return objs, hidden


def base_texture(mat):
    if mat is None or not mat.use_nodes:
        return None
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image is not None:
            for l in n.outputs["Color"].links:
                if l.to_socket.name in ("Base Color", "Color", "Emission Color"):
                    return n.image
    imgs = [n.image for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image is not None]
    return imgs[0] if imgs else None


def clay_material(name, rgba):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = rgba
    b.inputs["Roughness"].default_value = 1.0
    for s in ("Specular IOR Level", "Specular"):
        if s in b.inputs:
            b.inputs[s].default_value = 0.0
    return m


def skin_material(img, ao_strength, ao_dist):
    m = bpy.data.materials.new("skin_" + img.name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.interpolation = "Linear"
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    if ao_strength > 0:
        ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
        ao.inputs["Distance"].default_value = ao_dist
        ao.samples = 16
        mix = nt.nodes.new("ShaderNodeMix")     # factor = ao_strength: colour * mix(1, AO)
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = ao_strength
        nt.links.new(tex.outputs["Color"], mix.inputs[6])
        nt.links.new(ao.outputs["AO"], mix.inputs[7])
        nt.links.new(mix.outputs[2], em.inputs["Color"])
    else:
        nt.links.new(tex.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def flat_emission(name, rgba):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = rgba
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def is_leaf(name):
    return name.split(".")[0].endswith("_leaves")


def is_far_terrain(name):
    n = name.split(".")[0]
    return n in ("Ridges", "Hill") or n.startswith("Ridge")


def is_ground(name):
    n = name.split(".")[0]
    return is_far_terrain(name) or n.endswith("_skin") or (n.startswith("T") and n[1:2].isdigit())


def _alpha_clip(nt, tex, threshold=0.5):
    gt = nt.nodes.new("ShaderNodeMath")
    gt.operation = "GREATER_THAN"
    gt.inputs[1].default_value = threshold
    nt.links.new(tex.outputs["Alpha"], gt.inputs[0])
    return gt.outputs[0]


def vc_linear(nt):
    """M1 vertex colours carry sRGB values (Godot exports them unconverted); decode to linear for shading"""
    vc = nt.nodes.new("ShaderNodeVertexColor")
    gm = nt.nodes.new("ShaderNodeGamma")
    gm.inputs["Gamma"].default_value = 2.2
    nt.links.new(vc.outputs["Color"], gm.inputs["Color"])
    return gm.outputs["Color"]


def has_vc(obj):
    return bool(getattr(obj.data, "color_attributes", None)) and len(obj.data.color_attributes) > 0


def leaf_material(img, mode, clay_rgba=None, ao_strength=0.2):
    """foliage brush cards: alpha-clipped (binary), matte; clay = clay colour, skin = vertex colour x card shading x AO"""
    m = bpy.data.materials.new(("leafclay_" if mode == "clay" else "leafskin_") + img.name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.interpolation = "Linear"
    alpha = _alpha_clip(nt, tex)
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    if mode == "clay":
        b = nt.nodes.new("ShaderNodeBsdfPrincipled")
        b.inputs["Base Color"].default_value = clay_rgba
        b.inputs["Roughness"].default_value = 1.0
        for k in ("Specular IOR Level", "Specular"):
            if k in b.inputs:
                b.inputs[k].default_value = 0.0
        tr = nt.nodes.new("ShaderNodeBsdfTranslucent")   # light passes through thin leaf clusters: no black backfaces
        tr.inputs["Color"].default_value = clay_rgba
        tm = nt.nodes.new("ShaderNodeMixShader")
        tm.inputs["Fac"].default_value = 0.5
        nt.links.new(b.outputs["BSDF"], tm.inputs[1])
        nt.links.new(tr.outputs["BSDF"], tm.inputs[2])
        fill = nt.nodes.new("ShaderNodeEmission")      # small self-fill: dense clusters read as clay, not black holes
        fill.inputs["Color"].default_value = clay_rgba
        fill.inputs["Strength"].default_value = 0.22
        ad = nt.nodes.new("ShaderNodeAddShader")
        nt.links.new(tm.outputs["Shader"], ad.inputs[0])
        nt.links.new(fill.outputs["Emission"], ad.inputs[1])
        surf = ad.outputs["Shader"]
    else:
        vcl = vc_linear(nt)
        mul = nt.nodes.new("ShaderNodeMix")
        mul.data_type = "RGBA"
        mul.blend_type = "MULTIPLY"
        mul.inputs["Factor"].default_value = 1.0
        nt.links.new(vcl, mul.inputs[6])
        nt.links.new(tex.outputs["Color"], mul.inputs[7])
        col = mul.outputs[2]
        if ao_strength > 0:
            ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
            ao.inputs["Distance"].default_value = 1.0
            am = nt.nodes.new("ShaderNodeMix")
            am.data_type = "RGBA"
            am.blend_type = "MULTIPLY"
            am.inputs["Factor"].default_value = ao_strength
            nt.links.new(col, am.inputs[6])
            nt.links.new(ao.outputs["AO"], am.inputs[7])
            col = am.outputs[2]
        em = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(col, em.inputs["Color"])
        surf = em.outputs["Emission"]
    nt.links.new(alpha, mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(surf, mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    for attr, val in (("blend_method", "CLIP"), ("surface_render_method", "DITHERED"), ("alpha_threshold", 0.5)):
        if hasattr(m, attr):
            try:
                setattr(m, attr, val)
            except Exception:
                pass
    return m


def ridge_material(sky_rgba, ao_strength=0.0, sun_dir=(0.45, -0.35, 0.82)):
    """distant ridges / hills, not baked: painting-derived vertex colour (2-3 tonal stops written by the M1 builder),
    matte, a subtle paper grain, and distance haze blending into the sky colour"""
    m = bpy.data.materials.new("m2_ridge")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    vcl = vc_linear(nt)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 0.08                   # broad brush patches across the flanks
    noise.inputs["Detail"].default_value = 4.0
    grain = nt.nodes.new("ShaderNodeMapRange")
    grain.inputs["To Min"].default_value = 0.88
    grain.inputs["To Max"].default_value = 1.10
    nt.links.new(noise.outputs["Fac"], grain.inputs["Value"])
    gm = nt.nodes.new("ShaderNodeMix")
    gm.data_type = "RGBA"
    gm.blend_type = "MULTIPLY"
    gm.inputs["Factor"].default_value = 1.0
    nt.links.new(vcl, gm.inputs[6])
    nt.links.new(grain.outputs["Result"], gm.inputs[7])
    # slope tone stop: sun-facing flanks lighter, turned-away flanks cooler / darker (matte, no specular)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    dot = nt.nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = sun_dir
    nt.links.new(geo.outputs["Normal"], dot.inputs[0])
    lit = nt.nodes.new("ShaderNodeMapRange")
    lit.inputs["From Min"].default_value = -0.3
    lit.inputs["From Max"].default_value = 0.9
    lit.inputs["To Min"].default_value = 0.78
    lit.inputs["To Max"].default_value = 1.12
    nt.links.new(dot.outputs["Value"], lit.inputs["Value"])
    sl = nt.nodes.new("ShaderNodeMix")
    sl.data_type = "RGBA"
    sl.blend_type = "MULTIPLY"
    sl.inputs["Factor"].default_value = 1.0
    nt.links.new(gm.outputs[2], sl.inputs[6])
    nt.links.new(lit.outputs["Result"], sl.inputs[7])
    gm = sl
    camd = nt.nodes.new("ShaderNodeCameraData")
    haze = nt.nodes.new("ShaderNodeMapRange")
    haze.inputs["From Min"].default_value = 120.0
    haze.inputs["From Max"].default_value = 900.0
    haze.inputs["To Min"].default_value = 0.0
    haze.inputs["To Max"].default_value = 0.35
    haze.interpolation_type = "SMOOTHSTEP"
    nt.links.new(camd.outputs["View Distance"], haze.inputs["Value"])
    hm = nt.nodes.new("ShaderNodeMix")
    hm.data_type = "RGBA"
    nt.links.new(haze.outputs["Result"], hm.inputs["Factor"])
    nt.links.new(gm.outputs[2], hm.inputs[6])
    hm.inputs[7].default_value = sky_rgba
    em = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(hm.outputs[2], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def setup_world(rgba, strength):
    """camera rays see the exact background colour; everything else (sky fill light) gets it at `strength`"""
    w = bpy.data.worlds.new("bg")
    w.use_nodes = True
    nt = w.node_tree
    out = nt.nodes.get("World Output")
    fill = nt.nodes.get("Background")
    fill.inputs["Color"].default_value = rgba
    fill.inputs["Strength"].default_value = strength
    seen = nt.nodes.new("ShaderNodeBackground")
    seen.inputs["Color"].default_value = rgba
    seen.inputs["Strength"].default_value = 1.0
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(fill.outputs["Background"], mix.inputs[1])
    nt.links.new(seen.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    bpy.context.scene.world = w


def main():
    o = args()
    job = json.loads(Path(o["job"]).read_text(encoding="utf-8"))
    mode = o["mode"] or ("clay" if job.get("clay") else "skin")
    ao_strength = float(o["ao"])
    glb = Path(job["glb"])
    clear()
    sc = bpy.context.scene
    objs, hidden = import_glb(glb)
    meshes = [x for x in objs if x.type == "MESH" and not x.hide_render]
    for x in meshes:   # terrain / ridges / hillsides: smooth shading (imported normals are already averaged)
        if is_ground(x.name):
            for poly in x.data.polygons:
                poly.use_smooth = True
    env = {}
    envp = glb.parent / "m2_env.json"
    if mode == "skin" and envp.exists():
        env = json.loads(envp.read_text(encoding="utf-8"))
    hi = job.get("highlight", {})
    if mode == "clay":
        clay_rgba = srgb(job.get("blender_clay", "#b4ad9f"))
        clay = clay_material("clay", clay_rgba)
        leaf_cache = {}
        for x in meshes:
            nm = x.name.split(".")[0]
            if is_leaf(x.name):
                img = base_texture(x.material_slots[0].material) if x.material_slots else None
                if img is not None:
                    if img.name not in leaf_cache:
                        leaf_cache[img.name] = leaf_material(img, "clay", srgb("#cdc7bb"))   # bright neutral clay foliage
                    x.data.materials.clear()
                    x.data.materials.append(leaf_cache[img.name])
                    continue
            x.data.materials.clear()
            x.data.materials.append(clay_material("hi_" + nm, srgb(hi[nm])) if nm in hi else clay)
        bg = job.get("background", "#e9e4da")
        setup_world(srgb(bg), 0.62)     # soft studio fill: shaded walls stay mid-grey
        az, alt = math.radians(float(job.get("sun_az_deg", -140))), math.radians(float(job.get("sun_alt_deg", 44)))
        d_gltf = (math.cos(alt) * math.sin(az), math.sin(alt), -math.cos(alt) * math.cos(az))   # city.gd sun position dir
        d = (d_gltf[0], -d_gltf[2], d_gltf[1])                                                  # -> Blender Z-up
        sun = bpy.data.lights.new("sun", "SUN")
        sun.energy = 2.1                # low key light: soft, readable shadows only
        sun.angle = math.radians(6.0)        # soft penumbra
        so = bpy.data.objects.new("sun", sun)
        sc.collection.objects.link(so)
        z = Vector(d).normalized()
        so.rotation_euler = z.to_track_quat("Z", "Y").to_euler()   # light shines along -Z: point +Z at the sun
    else:
        cache = {}
        wp = env.get("water", {}).get("palette") if env else None
        water = flat_emission("water", srgb("#%02x%02x%02x" % tuple(int(v) for v in wp["shallow"])) if wp else srgb("#5a6e6e"))
        hz0 = env.get("sky", {}).get("horizon") if env else None
        ridge = ridge_material(srgb("#%02x%02x%02x" % tuple(int(v) for v in hz0)) if hz0 else srgb("#ece6d8"))
        for x in meshes:
            nm = x.name.split(".")[0]
            for i, slot in enumerate(x.material_slots):
                mat = slot.material
                if nm == "Water" or nm.startswith("Water_") or (mat and mat.name.startswith("m2_water")):
                    slot.material = water
                    continue
                if is_far_terrain(x.name) and has_vc(x):   # procedural ridges (older bakes without COLOR_0 keep their texture)
                    slot.material = ridge
                    continue
                if is_leaf(x.name) and has_vc(x):
                    img = base_texture(mat)
                    if img is not None:
                        key = ("leaf", img.name)
                        if key not in cache:
                            cache[key] = leaf_material(img, "skin", ao_strength=ao_strength)
                        slot.material = cache[key]
                    continue
                img = base_texture(mat)
                if img is None:
                    continue
                key = (img.name, nm == "Sky")
                if key not in cache:
                    cache[key] = skin_material(img, 0.0 if nm == "Sky" else ao_strength, 1.2)
                slot.material = cache[key]
        hz = env.get("sky", {}).get("horizon") if env else None
        setup_world(srgb("#%02x%02x%02x" % tuple(int(v) for v in hz)) if hz else srgb("#ece6d8"), 1.0)
    # render settings
    sc.render.resolution_x, sc.render.resolution_y = int(job["width"]), int(job["height"])
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    if o["engine"] == "cycles":
        sc.render.engine = "CYCLES"
        sc.cycles.samples = int(o["samples"])
        sc.cycles.use_denoising = True
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.compute_device_type = "OPTIX" if "OPTIX" in [d[0] for d in prefs.get_device_types(bpy.context)] else "CUDA"
            prefs.get_devices()
            for dv in prefs.devices:
                dv.use = True
            sc.cycles.device = "GPU"
        except Exception as e:   # CPU fallback
            print("cycles GPU unavailable:", e)
    else:
        sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
        ee = sc.eevee
        ee.taa_render_samples = int(o["samples"])
        for k, v in (("use_gtao", True), ("gtao_distance", 1.2), ("use_shadows", True), ("use_raytracing", True)):
            if hasattr(ee, k):
                setattr(ee, k, v)
    cam_data = bpy.data.cameras.new("cam")
    cam_data.clip_start, cam_data.clip_end = 0.1, 3000.0
    cam = bpy.data.objects.new("cam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    W, H = int(job["width"]), int(job["height"])
    cam_data.sensor_fit = "HORIZONTAL" if W >= H else "VERTICAL"
    frames = job["frames"]
    lo, hi_ = 0, len(frames)
    if o["range"]:
        lo, hi_ = [int(v) for v in o["range"].split(":")]
    out = Path(o["out"] or job["out"])
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for i in range(lo, min(hi_, len(frames))):
        if (out / ("f_%04d.png" % i)).exists():   # resume after an interrupted batch
            continue
        f = frames[i]
        M = Matrix(f["world_from_camera"])
        cam.matrix_world = C @ M
        k = f["intrinsics"]
        big = max(W, H)
        cam_data.angle = 2 * math.atan((W if W >= H else H) * 0.5 / (k["fx"] if W >= H else k["fy"]))
        cam_data.shift_x = (W * 0.5 - k["cx"]) / big
        cam_data.shift_y = (k["cy"] - H * 0.5) / big   # image y runs down: principal point above centre -> frame shifted down
        sc.render.filepath = str(out / ("f_%04d.png" % i))
        bpy.ops.render.render(write_still=True)
    dt = time.time() - t0
    n = min(hi_, len(frames)) - lo
    print(f"render_blender OK mode={mode} engine={sc.render.engine} frames={n} sec={dt:.1f} ({dt / max(n, 1):.2f} s/frame) "
          f"hidden_col={hidden} -> {out}")


main()
