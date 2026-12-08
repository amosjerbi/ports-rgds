"""Bring a .glb into the DS converter: decimate it in Blender and write triangles, uvs and textures.
Run with:  Blender -b --python tools/import_glb.py -- in.glb out.json target_tris
out.json: {"parts": [{"texture": "out_0.png" or null, "color": [r,g,b], "cut": bool, "double": bool, "tris": [[[x,y,z,u,v] x3], ...]}]}
Positions are in the model's own Y-up space (as three.js would load it); convert.py scales and places them."""
import bpy, sys, json, os
a = sys.argv[sys.argv.index('--') + 1:]
src, dst, target = a[0], a[1], int(a[2])
bpy.ops.wm.read_factory_settings(use_empty=True)
if src.lower().endswith(('.usd', '.usda', '.usdc', '.usdz')): bpy.ops.wm.usd_import(filepath=src)
else: bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
import bmesh
for o in meshes:   # weld split vertices (common in exported scans) so decimation can collapse edges
    bm = bmesh.new(); bm.from_mesh(o.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4 * max(o.dimensions))
    bm.to_mesh(o.data); bm.free()
for o in meshes: o.data.calc_loop_triangles()
total = sum(len(o.data.loop_triangles) for o in meshes)
big = sum(len(o.data.loop_triangles) for o in meshes if len(o.data.loop_triangles) > 100)
small = total - big
ratio = min(1.0, max(.001, (target - small) / max(1, big)))
parts, saved = {}, {}
base = os.path.splitext(dst)[0]
for ob in meshes:
    if len(ob.data.loop_triangles) > 100:
        if os.environ.get('REMESH'):   # untextured scans made of loose pieces: rebuild as one surface first
            r = ob.modifiers.new('remesh', 'REMESH'); r.mode = 'VOXEL'; r.voxel_size = max(ob.dimensions) / float(os.environ['REMESH'])
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get(); me = ob.evaluated_get(dg).to_mesh(); me.calc_loop_triangles()
            ratio_ob = min(1, target * len(ob.data.loop_triangles) / max(1, big) / max(1, len(me.loop_triangles)))
            ob.evaluated_get(dg).to_mesh_clear()
            m = ob.modifiers.new('dec', 'DECIMATE'); m.ratio = ratio_ob; m.use_collapse_triangulate = True
        else:
            m = ob.modifiers.new('dec', 'DECIMATE'); m.ratio = ratio; m.use_collapse_triangulate = True
        for k in range(3):   # very dense meshes stop short of the ratio: decimate the result again
            dg = bpy.context.evaluated_depsgraph_get(); me = ob.evaluated_get(dg).to_mesh(); me.calc_loop_triangles()
            n, want = len(me.loop_triangles), len(ob.data.loop_triangles) * ratio
            ob.evaluated_get(dg).to_mesh_clear()
            if n <= want * 1.25: break
            m = ob.modifiers.new('dec%d' % k, 'DECIMATE'); m.ratio = max(.01, want / n); m.use_collapse_triangulate = True
    dg = bpy.context.evaluated_depsgraph_get()
    me = ob.evaluated_get(dg).to_mesh(); me.calc_loop_triangles()
    uv = me.uv_layers.active.data if me.uv_layers.active else None
    mw = ob.matrix_world
    for t in me.loop_triangles:
        mat = me.materials[t.material_index] if me.materials else None
        key = (mat.name if mat else '_none') + ('|' + ob.name if src.lower().endswith('.usdz') else '')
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
