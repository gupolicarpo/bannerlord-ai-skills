"""Textures only: material PBR -> <mesh>_d/_n/_s.png. Never saves the .blend.
blender -b --factory-startup <file.blend> --python art_textures.py -- <mesh> <folder> [troop|lord]"""
import os
import sys
import bpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_art

a = bl_art.script_args()
name, out = a[:2]
tier = a[2] if len(a) > 2 else "troop"
print("TEXTURES_OK", bl_art.bannerlord_textures(bpy.data.objects[name], out, tier=tier))
