"""Bring a .glb into the DS converter: decimate it in Blender and write triangles, uvs and textures.
Run with:  Blender -b --python tools/import_glb.py -- in.glb out.json target_tris
out.json: {"parts": [{"texture": "out_0.png" or null, "color": [r,g,b], "cut": bool, "double": bool, "tris": [[[x,y,z,u,v] x3], ...]}]}
Positions are in the model's own Y-up space (as three.js would load it); convert.py scales and places them."""
import bpy, sys, json, os
a = sys.argv[sys.argv.index('--') + 1:]
src, dst, target = a[0], a[1], int(a[2])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
for o in meshes: o.data.calc_loop_triangles()
total = sum(len(o.data.loop_triangles) for o in meshes)
big = sum(len(o.data.loop_triangles) for o in meshes if len(o.data.loop_triangles) > 100)
small = total - big
ratio = min(1.0, max(.02, (target - small) / max(1, big)))
parts, saved = {}, {}
base = os.path.splitext(dst)[0]
for ob in meshes:
    if len(ob.data.loop_triangles) > 100:
        m = ob.modifiers.new('dec', 'DECIMATE'); m.ratio = ratio; m.use_collapse_triangulate = True
    dg = bpy.context.evaluated_depsgraph_get()
    me = ob.evaluated_get(dg).to_mesh(); me.calc_loop_triangles()
    uv = me.uv_layers.active.data if me.uv_layers.active else None
    mw = ob.matrix_world
    for t in me.loop_triangles:
        mat = me.materials[t.material_index] if me.materials else None
        key = mat.name if mat else '_none'
        if key not in parts:
            tex, col, cut = None, [.8, .8, .8], False
            if mat and mat.node_tree:
                for n in mat.node_tree.nodes:
                    if n.type == 'TEX_IMAGE' and n.image:
                        if n.image.name not in saved:
                            path = '%s_%d.png' % (base, len(saved))
                            img = n.image.copy(); img.filepath_raw = path; img.file_format = 'PNG'; img.save()
                            saved[n.image.name] = os.path.basename(path)
                        tex = saved[n.image.name]
                    if n.type == 'BSDF_PRINCIPLED':
                        col = list(n.inputs['Base Color'].default_value)[:3]
                cut = getattr(mat, 'blend_method', 'OPAQUE') != 'OPAQUE' and tex is not None
            parts[key] = dict(name=key, texture=tex, color=col, cut=cut, double=not (mat and mat.use_backface_culling), tris=[])
        tri = []
        for li in t.loops:
            v = mw @ me.vertices[me.loops[li].vertex_index].co
            u = uv[li].uv if uv else (0, 0)
            tri.append([v.x, v.z, -v.y, u[0], u[1]])   # Blender Z-up back to glTF Y-up
        parts[key]['tris'].append(tri)
json.dump({'parts': list(parts.values())}, open(dst, 'w'))
print('GLB', {k: len(p['tris']) for k, p in parts.items()}, 'textures', saved)
