# Run with: Blender -b --python decimate_shield.py -- in.fbx out.json ratio
import bpy, sys, json, bmesh
a = sys.argv[sys.argv.index('--') + 1:]
src, dst, ratio = a[0], a[1], float(a[2])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=src)
tris = []
for ob in [o for o in bpy.context.scene.objects if o.type == 'MESH']:
    bpy.context.view_layer.objects.active = ob
    m = ob.modifiers.new('dec', 'DECIMATE'); m.ratio = ratio; m.use_collapse_triangulate = True
    dg = bpy.context.evaluated_depsgraph_get()
    me = ob.evaluated_get(dg).to_mesh()
    me.calc_loop_triangles()
    uv = me.uv_layers.active.data
    mw = ob.matrix_world
    for t in me.loop_triangles:
        tri = []
        for li in t.loops:
            v = mw @ me.vertices[me.loops[li].vertex_index].co
            tri.append([v.x, v.z, -v.y, uv[li].uv.x, uv[li].uv.y])   # back to Y-up, as three.js sees it
        tris.append(tri)
json.dump({'tris': tris}, open(dst, 'w'))
print('SHIELD TRIS', len(tris))
