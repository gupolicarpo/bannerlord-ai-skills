"""Bannerlord standard check, read-only: never saves.
blender -b --factory-startup <file.blend> --python art_check.py -- <mesh> [<mesh> ...]"""
import os
import sys
import bpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_art

names = bl_art.script_args()
arm = bpy.data.objects.get(bl_art.SKELETON)
if arm:
    bl_art.print_checks("skeleton %s" % arm.name, bl_art.check_skeleton(arm))
errors = 0
for name in names:
    ob = bpy.data.objects.get(name)
    if ob is None or ob.type != "MESH":
        print("CHECK %s\n  ERROR mesh does not exist in the file saved on disk" % name)
        errors += 1
        continue
    rows = bl_art.check_mesh(ob, arm)
    bl_art.print_checks(name, rows)
    errors += sum(r[0] == "ERROR" for r in rows)
print("CHECK_DONE errors=%d" % errors)
