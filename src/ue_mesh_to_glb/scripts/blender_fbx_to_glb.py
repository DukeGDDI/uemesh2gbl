"""Runs INSIDE Blender (headless), one launch for the whole batch.

  blender --background --python blender_fbx_to_glb.py -- <fbx_dir> <mapping.json>

mapping.json: {"<file_id>": {"name": "SM_Display", "glb": "/abs/out/path.glb", "slot_names": ["MM_Base", ...],
 "slot_materials": ["MM_Base", ...]}}
(slot_names = Unreal's material slot names in order; the GLB materials are renamed to them.)
Prints one line per mesh:  CONVERTED <file_id> -> <glb> slots: ["Mat_A", ...]   or   FAILED <file_id>: <reason>
Adapted from the user's earlier fbx_to_glb.py (texture attach feature intentionally left out).
"""
import json
import os
import re
import sys
import traceback

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
fbx_dir, mapping_path = args[0], args[1]
mapping = json.load(open(mapping_path, encoding="utf-8"))

for file_id, info in mapping.items():
    try:
        path = os.path.join(fbx_dir, file_id + ".fbx")
        if not os.path.exists(path):
            raise RuntimeError("no FBX file was exported for this mesh")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=path, use_custom_normals=True)
        # drop Unreal's convex collision hulls and anything that is not a mesh
        for o in list(bpy.context.scene.objects):
            if o.name.startswith("UCX_") or o.type != "MESH":
                bpy.data.objects.remove(o, do_unlink=True)
        meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        if len(meshes) != 1:
            raise RuntimeError("expected exactly one render mesh, found %d: %s" % (len(meshes), [o.name for o in meshes]))
        ob = meshes[0]
        ob.name = info["name"]
        me = ob.data
        # merge slots that use the SAME material, keep first-appearance order
        unique, remap, first_slot = [], {}, []
        for i, slot in enumerate(ob.material_slots):
            mat = slot.material
            if mat not in unique:
                unique.append(mat)
                first_slot.append(i)
            remap[i] = unique.index(mat)
        # The FBX carries material names (lambert1 / MM_Base ...), not Unreal's slot names. Match each
        # material to the Unreal slot that uses it (by material name), else fall back to slot position.
        # A merged material takes the name of the first Unreal slot that used it. Two passes avoid
        # Blender's ".001" suffix when a new name equals another material's old name.
        unreal_names = info.get("slot_names") or []
        unreal_mats = info.get("slot_materials") or []
        wanted = None
        if unreal_names and len(unreal_mats) == len(unreal_names):
            wanted = []
            for mat in unique:
                base = re.sub(r"\.\d{3}$", "", mat.name) if mat else ""
                idx = next((i for i, m in enumerate(unreal_mats) if m == base), None)
                if idx is None:
                    wanted = None
                    break
                wanted.append(unreal_names[idx])
        if wanted is not None and len(set(wanted)) != len(wanted):
            wanted = None  # two Unreal slots share one material: fall through to the order-based rules
        if wanted is None and unreal_names and len(unreal_names) == len(unique):
            wanted = list(unreal_names)  # one distinct FBX material per Unreal slot, same order
        if wanted is None and unreal_names and len(unreal_names) == len(ob.material_slots):
            wanted = [unreal_names[i] for i in first_slot]
        if wanted is not None and len(set(wanted)) != len(wanted):
            wanted = None
        if wanted is not None:
            for n, mat in enumerate(unique):
                if mat is not None:
                    mat.name = "__m2g_tmp_%d" % n
            for mat, name in zip(unique, wanted):
                if mat is not None:
                    mat.name = name
        elif unreal_names:
            print("NOTE %s: could not match Unreal slots %s to the FBX materials; names left as in the FBX"
                  % (file_id, unreal_names))
        new_index = [remap.get(p.material_index, 0) for p in me.polygons]  # clearing slots resets indices
        me.materials.clear()
        for mat in unique:
            me.materials.append(mat)
        for p, idx in zip(me.polygons, new_index):
            p.material_index = idx
        bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        # Unreal is cm; the FBX carries a 0.01 scale. Bake it so vertices are metres.
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        out = info["glb"]
        os.makedirs(os.path.dirname(out), exist_ok=True)
        bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_yup=True, export_apply=False,
                                  export_texcoords=True, export_normals=True, export_materials="EXPORT",
                                  use_selection=False)
        print("CONVERTED %s -> %s slots: %s" % (file_id, out, json.dumps([m.name if m else "" for m in unique])))
    except Exception as e:
        traceback.print_exc()
        print("FAILED %s: %s" % (file_id, str(e).replace("\n", " ")))
sys.stdout.flush()
