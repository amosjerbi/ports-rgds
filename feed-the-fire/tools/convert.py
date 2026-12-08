#!/usr/bin/env python3
"""Turns the web page's scene into Nintendo DS data (build/gen/scene_data.c/.h).

Sources (tools/src_assets, pulled out of web/index.html by extract.py):
  scene.json      the Blockbench model the page embeds
  shield_lo.json  HylianShield.fbx decimated to ~360 triangles in Blender (decimate_shield.py)
  shield.png      its colour texture
  sword.json      the sword (positions, uvs, textures)
  mantel.json     the carved mantel beam's two textures
The rest (room extension, mantel decor, plants, throwables) is rebuilt here from the
page's own geometry code, with the same sizes and placements.

The camera never moves, so static geometry is lit offline: each vertex stores how much
of the fill light, the fire's point light and the mantel's point light it receives, and
the DS mixes those per frame with the fire's live strength and colour.
"""
import base64, io, json, math, pathlib, random, sys
from PIL import Image, ImageDraw, ImageFont
import numpy as np, warnings
warnings.filterwarnings('ignore', category=DeprecationWarning)

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE / 'src_assets'
OUT = HERE.parent / 'build' / 'gen'
PREVIEW = '--preview' in sys.argv
random.seed(7)

# ------------------------------------------------------------------ math
def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def mul(a, k): return (a[0] * k, a[1] * k, a[2] * k)
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def length(a): return math.sqrt(dot(a, a))
def norm(a):
    l = length(a)
    return (a[0] / l, a[1] / l, a[2] / l) if l > 1e-9 else (0.0, 1.0, 0.0)

def mm(A, B): return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
def mv(M, v): return (M[0][0] * v[0] + M[0][1] * v[1] + M[0][2] * v[2], M[1][0] * v[0] + M[1][1] * v[1] + M[1][2] * v[2], M[2][0] * v[0] + M[2][1] * v[1] + M[2][2] * v[2])
def rx(a): c, s = math.cos(a), math.sin(a); return [[1, 0, 0], [0, c, -s], [0, s, c]]
def ry(a): c, s = math.cos(a), math.sin(a); return [[c, 0, s], [0, 1, 0], [-s, 0, c]]
def rz(a): c, s = math.cos(a), math.sin(a); return [[c, -s, 0], [s, c, 0], [0, 0, 1]]
def euler(x, y, z, order='XYZ'):
    R = {'X': rx(x), 'Y': ry(y), 'Z': rz(z)}
    return mm(mm(R[order[0]], R[order[1]]), R[order[2]])
def scl(sx, sy, sz): return [[sx, 0, 0], [0, sy, 0], [0, 0, sz]]
I3 = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]

class Xf:
    """An affine transform p -> M p + t (three.js Object3D: position, rotation, scale)."""
    def __init__(s, M=None, t=(0, 0, 0)): s.M, s.t = M or I3, t
    @staticmethod
    def of(pos=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), order='XYZ'):
        return Xf(mm(euler(*rot, order), scl(*scale)), pos)
    def __mul__(s, o): return Xf(mm(s.M, o.M), add(mv(s.M, o.t), s.t))
    def p(s, v): return add(mv(s.M, v), s.t)
    def n(s, v):   # normals: inverse transpose
        M = np.linalg.inv(np.array(s.M)).T
        return norm(tuple(M @ np.array(v)))

def rgb(hexv): return ((hexv >> 16 & 255) / 255, (hexv >> 8 & 255) / 255, (hexv & 255) / 255)
def rgb15(c): return (min(31, int(c[0] * 31 + .5))) | (min(31, int(c[1] * 31 + .5)) << 5) | (min(31, int(c[2] * 31 + .5)) << 10)

def dataurl(s): return Image.open(io.BytesIO(base64.b64decode(s.split(',', 1)[1])))

# ------------------------------------------------------------------ textures
FMT_A3I5, FMT_PAL4, FMT_PAL16, FMT_PAL256, FMT_A5I3 = 1, 2, 3, 4, 6
class Textures:
    def __init__(s): s.list, s.ids = [], {}
    def _push(s, name, w, h, fmt, data, pal, repeat, transp, img):
        s.ids[name] = len(s.list)
        s.list.append(dict(name=name, w=w, h=h, fmt=fmt, data=bytes(data), pal=pal, repeat=repeat, transp=transp, img=img))
        return s.ids[name]
    def add(s, name, im, repeat=False, cut=False, size=None):
        if name in s.ids: return s.ids[name]
        im = im.convert('RGBA')
        if size: im = im.resize(size, Image.LANCZOS if size[0] < im.size[0] else Image.NEAREST)
        w, h = im.size
        assert w & (w - 1) == 0 and h & (h - 1) == 0, name
        px = list(im.getdata())
        mask = [a >= 128 for (_, _, _, a) in px] if cut else [True] * len(px)
        cols = sorted({p[:3] for p, m in zip(px, mask) if m})
        room = 255 if cut else 256
        if len(cols) > room:
            q = im.convert('RGB').quantize(room, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
            qp = q.getpalette()[:room * 3]
            pal = [tuple(qp[i * 3:i * 3 + 3]) for i in range(room)]
            idx = list(q.getdata())
        else:
            pal = cols
            lut = {c: i for i, c in enumerate(cols)}
            idx = [lut[p[:3]] if m else 0 for p, m in zip(px, mask)]
        off = 1 if cut else 0
        data = [(i + off) if m else 0 for i, m in zip(idx, mask)]
        pal15 = ([0] if cut else []) + [rgb15((c[0] / 255, c[1] / 255, c[2] / 255)) for c in pal]
        shown = Image.new('RGBA', (w, h))
        shown.putdata([(pal[i][0], pal[i][1], pal[i][2], 255) if m else (0, 0, 0, 0) for i, m in zip(idx, mask)])
        return s._push(name, w, h, FMT_PAL256, data, pal15, repeat, cut, shown)
    def add_a5i3(s, name, im, ncol=8):
        """colour from a small palette, 5-bit alpha per texel (particles, glow)"""
        im = im.convert('RGBA'); w, h = im.size
        q = im.convert('RGB').quantize(ncol, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        qp = (q.getpalette() + [0] * 48)[:ncol * 3]
        pal = [rgb15((qp[i * 3] / 255, qp[i * 3 + 1] / 255, qp[i * 3 + 2] / 255)) for i in range(ncol)]
        data = [i | (min(31, a * 32 // 256) << 3) for i, (_, _, _, a) in zip(q.getdata(), im.getdata())]
        return s._push(name, w, h, FMT_A5I3, data, pal + [0] * (8 - ncol), False, False, im)
    def add_pal4(s, name, idx_rows, pal):
        """2bpp: idx_rows is a list of rows of palette indices; index 0 transparent"""
        h, w = len(idx_rows), len(idx_rows[0])
        flat = [v for r in idx_rows for v in r]
        data = [flat[i] | flat[i + 1] << 2 | flat[i + 2] << 4 | flat[i + 3] << 6 for i in range(0, len(flat), 4)]
        return s._push(name, w, h, FMT_PAL4, data, pal, False, True, None)

TEX = Textures()

# ------------------------------------------------------------------ scene camera (fixed, as on the page)
ASPECT = 256 / 192
T20 = math.tan(math.radians(20))
CAM_D = max(74 / T20, 60 / (T20 * ASPECT))
# the page's framing, nudged up and back a little so the shield's top fits the DS's 4:3 screen
CAM = (0.0, 80.0, CAM_D * 1.06 + 10)
LOOK = (0.0, 73.0, -10.0)
FIRE_POS, FIRE_RANGE = (4.0, 34.0, -6.0), 300.0
MANTEL_POS, MANTEL_RANGE = (0.0, 112.0, 26.0), 110.0
FILL_DIR = norm((0, 80, 200))

def view_basis():
    f = norm(sub(LOOK, CAM)); r = norm(cross(f, (0, 1, 0))); u = cross(r, f)
    return f, r, u
VF, VR, VU = view_basis()
def to_view(p):
    d = sub(p, CAM)
    return (dot(d, VR), dot(d, VU), dot(d, VF))   # x right, y up, z forward (depth)
def outside_view(pts):
    """True when the polygon lies wholly outside the view frustum (with a margin)."""
    vs = [to_view(p) for p in pts]
    tx, ty = T20 * ASPECT * 1.08, T20 * 1.08
    if all(z < 1 for _, _, z in vs): return True
    if all(x > tx * z for x, _, z in vs) or all(x < -tx * z for x, _, z in vs): return True
    if all(y > ty * z for _, y, z in vs) or all(y < -ty * z for _, y, z in vs): return True
    return False

# ------------------------------------------------------------------ static geometry
# poly: dict(pts, uvs, tex, color, mode, nrm(list per vertex), alpha, closed)
STATIC = []
def face_normal(pts):
    n = (0, 0, 0)
    for i in range(1, len(pts) - 1): n = add(n, cross(sub(pts[i], pts[0]), sub(pts[i + 1], pts[0])))
    return norm(n)

def add_static(pts, uvs=None, tex=None, color=(1, 1, 1), mode='lit', nrms=None, closed=False, alpha=31):
    """mode: lit (fire/fill/mantel light), glow (lit + log ember glow), basic (unlit), decor (own colour, dimmed with the fire)"""
    if outside_view(pts): return
    fn = face_normal(pts)
    facing = dot(fn, sub(CAM, pts[0])) > 0
    if not facing:
        if closed: return              # back of a solid: never seen from the fixed camera
        pts, uvs = pts[::-1], (uvs[::-1] if uvs else None)
        nrms = [mul(n, -1) for n in nrms[::-1]] if nrms else None
        fn = mul(fn, -1)
    if nrms is None: nrms = [fn] * len(pts)
    else: nrms = [n if dot(n, fn) > -0.2 else mul(n, -1) for n in nrms]
    STATIC.append(dict(pts=pts, uvs=uvs or [(0, 0)] * len(pts), tex=tex, color=color, mode=mode, nrms=nrms, alpha=alpha))

# three.js BoxGeometry faces, in its material order px nx py ny pz nz
def box_faces(w, h, d):
    planes = [('z', 'y', 'x', -1, -1, d, h, w), ('z', 'y', 'x', 1, -1, d, h, -w),
              ('x', 'z', 'y', 1, 1, w, d, h), ('x', 'z', 'y', 1, -1, w, d, -h),
              ('x', 'y', 'z', 1, -1, w, h, d), ('x', 'y', 'z', -1, -1, w, h, -d)]
    out = []
    for (u, v, wax, ud, vd, W, H, D) in planes:
        g = {}
        for iy in (0, 1):
            for ix in (0, 1):
                vec = {}
                vec[u] = (ix * W - W / 2) * ud; vec[v] = (iy * H - H / 2) * vd; vec[wax] = D / 2
                g[(ix, iy)] = ((vec['x'], vec['y'], vec['z']), (ix, 1 - iy))
        quad = [g[(0, 0)], g[(0, 1)], g[(1, 1)], g[(1, 0)]]
        out.append(([q[0] for q in quad], [q[1] for q in quad]))
    return out

def subdivide(pts, uvs, nx, ny):
    """split a quad (corners in order) into nx*ny quads, bilinear in position and uv"""
    def lerp2(a, b, c, d, s, t, f):
        top = f(a, b, s); bot = f(d, c, s); return f(top, bot, t)
    lp = lambda a, b, k: tuple(a[i] + (b[i] - a[i]) * k for i in range(len(a)))
    out = []
    for j in range(ny):
        for i in range(nx):
            cs = [(i / nx, j / ny), (i / nx, (j + 1) / ny), ((i + 1) / nx, (j + 1) / ny), ((i + 1) / nx, j / ny)]
            # corner order of the source quad: 0 (s0,t0), 1 (s0,t1), 2 (s1,t1), 3 (s1,t0)
            P = [lerp2(pts[0], pts[3], pts[2], pts[1], s, t, lp) for s, t in cs]
            U = [lerp2(uvs[0], uvs[3], uvs[2], uvs[1], s, t, lp) for s, t in cs]
            out.append((P, U))
    return out

def add_box(xf, w, h, d, texs, color=(1, 1, 1), repeat=(1, 1), faces=range(6), mode='lit'):
    for fi, (pts, uvs) in enumerate(box_faces(w, h, d)):
        if fi not in faces: continue
        tex = texs[fi] if isinstance(texs, (list, tuple)) else texs
        P = [xf.p(p) for p in pts]
        U = [(u * repeat[0], v * repeat[1]) for u, v in uvs]
        nx = max(1, math.ceil(repeat[0] / 24)); ny = max(1, math.ceil(repeat[1] / 24))
        for sp, su in subdivide(P, U, nx, ny):
            add_static(sp, su, tex, color, mode, closed=True)

# ------------------------------------------------------------------ the Blockbench model
bb = json.load(open(SRC / 'scene.json'))
BBTEX = {}
for i, t in enumerate(bb['textures']):
    BBTEX[i] = dict(name=t['name'].replace('.png', ''), img=dataurl(t['source']), size=t.get('uv_width', 16))
def bbtex(i, repeat=False):
    t = BBTEX[i]; return TEX.add(t['name'] + ('_rep' if repeat else ''), t['img'], repeat=repeat)
def bbtex_by(name, repeat=False):
    return bbtex(next(i for i, t in BBTEX.items() if t['name'] == name), repeat)

group_of = {}
for g, node in zip(bb['groups'], bb['outliner']):
    for c in node['children']:
        if isinstance(c, str): group_of[c] = g['name']

def element_polys(el):
    """yield (pts, uvs, texindex, closed) in world space, as the page builds them"""
    r = el.get('rotation') or [0, 0, 0]
    R = euler(*[math.radians(a) for a in r], order='ZYX')
    o = tuple(el['origin'])
    if el['type'] == 'cube':
        s = [abs(el['to'][i] - el['from'][i]) or .01 for i in range(3)]
        c = tuple((el['from'][i] + el['to'][i]) / 2 - o[i] for i in range(3))
        tex = el['faces']['north']['texture']
        for pts, uvs in box_faces(*s):
            yield [add(o, mv(R, add(p, c))) for p in pts], uvs, tex, True
    else:
        for f in el['faces'].values():
            if f.get('texture') is None: continue
            size = BBTEX[f['texture']]['size']
            vs = f['vertices']
            if len(vs) == 4:
                # Blockbench stores quads unordered: the page draws triangles 0,1,2 and 0,2,3
                tris = [[vs[0], vs[1], vs[2]], [vs[0], vs[2], vs[3]]]
            else:
                tris = [vs]
            for tri in tris:
                pts = [add(o, mv(R, tuple(el['vertices'][k]))) for k in tri]
                uvs = [(f['uv'][k][0] / size, 1 - f['uv'][k][1] / size) for k in tri]
                yield pts, uvs, f['texture'], False

HIDDEN = {'fire', 'smoke_swirls', 'cauldron', 'vase_and_flower'}
pear_parts = {'spooky': [], 'lying': []}
for el in bb['elements']:
    grp = group_of.get(el['uuid'])
    if grp in HIDDEN: continue
    if grp == 'pears':
        pear_parts['spooky' if 'spooky' in el['name'] else 'lying'].append(el)
        continue
    mode = 'glow' if grp == 'grate_and_logs' and el['name'].startswith('log') else 'lit'
    for pts, uvs, ti, closed in element_polys(el):
        add_static(pts, uvs, bbtex(ti), mode=mode, closed=closed)

# ------------------------------------------------------------------ room carries on past the model's edges
def room():
    wall, dark, hearth = bbtex_by('wall_wood', True), bbtex_by('dark_wood', True), bbtex_by('hearth', True)
    # back wall 800x400: front face only
    add_box(Xf.of((0, 80, -42)), 800, 400, 2, wall, repeat=(66, 6), faces=[4])
    for side in (-1, 1):
        # side shelves continuing the mantel line: front, top, bottom, inner end
        add_box(Xf.of((side * 250, 96, -26)), 300, 8, 28, dark, repeat=(10, 1), faces=[4, 2, 3, 1 if side > 0 else 0])
        add_box(Xf.of((side * 250, 5, -6)), 300, 10, 60, hearth, repeat=(12, 2), faces=[4, 2, 1 if side > 0 else 0])
    # floor: the page's 800x600 slab, clipped where the camera stands
    zmax = CAM[2] + 4
    rz_ = 22 * zmax / 600
    pts = [(-400, 0, 0), (-400, 0, zmax), (400, 0, zmax), (400, 0, 0)]
    uvs = [(0, 22), (0, 22 - rz_), (30, 22 - rz_), (30, 22)]
    for sp, su in subdivide(pts, uvs, 4, 3):
        add_static(sp, su, hearth, closed=True)
room()

# ------------------------------------------------------------------ mantel beam, shield, sword, ocarina
MANTEL_TOP, SHIELD_Z, SWORD_Z = 110, -33.5, -35.6
mt = json.load(open(SRC / 'mantel.json'))
beam_wood = TEX.add('beam_wood', dataurl(mt['wood']))
beam_front = TEX.add('beam_front', dataurl(mt['front']))
add_box(Xf.of((0, MANTEL_TOP - 7, -7.5)), 150, 14, 33, [beam_wood, beam_wood, beam_wood, beam_wood, beam_front, beam_wood])

def stockings():
    """three socks hung from the front of the mantel beam, toes pointing the same way, between the ivy and above the arch"""
    white = rgb(0xffffff)
    for x, col, sw in ((-36, rgb(0xff5050), .06), (0, rgb(0x58c050), -.04), (36, rgb(0xff5050), .05)):
        k = 2.2
        base = Xf.of((x, MANTEL_TOP - 14 - 5.8 * k, 10.6), (0, 0, sw), (k, k, k))   # cuff top just under the beam
        for (w, h, d), pos, c in (((3, 6, 2.2), (0, 1.5, 0), col), ((3.3, 1.6, 2.5), (0, 5, 0), white), ((3, 1.2, 2.25), (0, 2, 0), white),
                                  ((5, 2.6, 2.2), (1, -2.4, 0), col), ((1.4, 2.7, 2.3), (3.2, -2.4, 0), white), ((1.2, 2.7, 2.3), (-1.1, -2.4, 0), white)):
            add_box(base * Xf.of(pos), w, h, d, None, color=c)
        # the loop it hangs from
        add_box(base * Xf.of((-1, 6.4, 0)), .5, 1.6, .5, None, color=rgb(0x3a2416))

def bbox(pts):
    xs, ys, zs = zip(*pts)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

def shield():
    tris = json.load(open(SRC / 'shield_lo.json'))['tris']
    P = [[tuple(v[:3]) for v in t] for t in tris]
    UV = [[(v[3], v[4]) for v in t] for t in tris]
    # smooth normals, as in the FBX
    acc = {}
    key = lambda p: (round(p[0], 4), round(p[1], 4), round(p[2], 4))
    for t in P:
        fn = cross(sub(t[1], t[0]), sub(t[2], t[0]))
        for p in t: acc[key(p)] = add(acc.get(key(p), (0, 0, 0)), fn)
    N = [[norm(acc[key(p)]) for p in t] for t in P]
    allp = [p for t in P for p in t]
    lo, hi = bbox(allp); size = sub(hi, lo)
    rot = [0, 0, 0]
    if size[0] < size[1] and size[0] < size[2]: rot[1] = math.pi / 2
    elif size[1] < size[0] and size[1] < size[2]: rot[0] = -math.pi / 2
    rot[1] += 0   # the page adds a half turn here; with Blender's axis conversion the front already faces the room
    R = Xf.of(rot=tuple(rot))
    P2 = [[R.p(p) for p in t] for t in P]
    lo, hi = bbox([p for t in P2 for p in t]); k = 30 / (hi[1] - lo[1])
    lo, hi = mul(lo, k), mul(hi, k)
    c = mul(add(lo, hi), .5)
    holder = Xf.of((-c[0], -c[1], -lo[2]), scale=(k, k, k)) * R
    final = Xf.of((0, 131, SHIELD_Z), scale=(1.5, 1.5, 1.5)) * holder
    tex = TEX.add('shield', Image.open(SRC / 'shield.png'), size=(128, 128))
    for t, uv, n in zip(P, UV, N):
        add_static([final.p(p) for p in t], uv, tex, nrms=[final.n(x) for x in n], closed=True)
shield()

def sword():
    d = json.load(open(SRC / 'sword.json'))
    texs = [TEX.add('sword%d' % i, dataurl(s), cut=True) for i, s in enumerate(d['textures'])]
    tris = []
    for m in d['meshes']:
        pos, uv = m['position'], m['uv']
        for i in range(0, len(pos) // 9):
            tris.append(([tuple(pos[i * 9 + j * 3:i * 9 + j * 3 + 3]) for j in range(3)],
                         [tuple(uv[i * 6 + j * 2:i * 6 + j * 2 + 2]) for j in range(3)], texs[m['texture']]))
    lo, hi = bbox([p for t in tris for p in t[0]]); c = mul(add(lo, hi), .5); sz = sub(hi, lo)
    k = 84 / sz[1]
    xf = Xf.of((0, 131, SWORD_Z), (0, 0, math.radians(51)), (1.35, 1.35, 1.35)) * Xf.of(scale=(k, k, k)) * Xf.of(mul(c, -1))
    for pts, uvs, tx in tris:
        add_static([xf.p(p) for p in pts], uvs, tx)
sword()

# simple geometry generators (three.js layouts), returning polys as (pts, uvs) in local space
def lathe(profile, segs):
    out = []
    ring = lambda p, i: (p[0] * math.sin(i / segs * 2 * math.pi), p[1], p[0] * math.cos(i / segs * 2 * math.pi))
    for j in range(len(profile) - 1):
        a, b = profile[j], profile[j + 1]
        if a == b: continue
        for i in range(segs):
            q = [ring(a, i), ring(b, i), ring(b, i + 1), ring(a, i + 1)]
            if a[0] == 0: q = [q[0], q[1], q[2]]
            elif b[0] == 0: q = [q[0], q[1], q[3]]
            out.append((q, [(0, 0)] * len(q)))
    return out

def cylinder(rt, rb, h, segs, caps=True):
    out = []
    P = lambda r, y, i: (r * math.sin(i / segs * 2 * math.pi), y, r * math.cos(i / segs * 2 * math.pi))
    for i in range(segs):
        q = [P(rt, h / 2, i), P(rb, -h / 2, i), P(rb, -h / 2, i + 1), P(rt, h / 2, i + 1)]
        uv = [(i / segs, 1), (i / segs, 0), ((i + 1) / segs, 0), ((i + 1) / segs, 1)]
        out.append((q, uv))
    if caps:
        for y, r, sgn in ((h / 2, rt, 1), (-h / 2, rb, -1)):
            for i in range(segs):
                a, b = i / segs * 2 * math.pi, (i + 1) / segs * 2 * math.pi
                tri = [(0, y, 0), P(r, y, i), P(r, y, i + 1)]
                uv = [(.5, .5), (math.cos(a) * .5 + .5, math.sin(a) * .5 * sgn + .5), (math.cos(b) * .5 + .5, math.sin(b) * .5 * sgn + .5)]
                if dot(face_normal(tri), (0, sgn, 0)) < 0: tri, uv = tri[::-1], uv[::-1]
                out.append((tri, uv))
    return out

def sphere(r, ws, hs):
    V = lambda ix, iy: (-r * math.cos(ix / ws * 2 * math.pi) * math.sin(iy / hs * math.pi), r * math.cos(iy / hs * math.pi),
                        r * math.sin(ix / ws * 2 * math.pi) * math.sin(iy / hs * math.pi))
    out = []
    for iy in range(hs):
        for ix in range(ws):
            q = [V(ix, iy), V(ix, iy + 1), V(ix + 1, iy + 1), V(ix + 1, iy)]
            if iy == 0: q = [q[0], q[1], q[2]]
            elif iy == hs - 1: q = [q[0], q[1], q[3]]
            if dot(face_normal(q), mul(add(q[0], q[-1]), .5)) < 0: q = q[::-1]
            out.append((q, [(0, 0)] * len(q)))
    return out

def outward(polys, center=(0, 0, 0)):
    """make every polygon wind outward from a centre (for solids built here)"""
    res = []
    for q, uv in polys:
        c = mul(tuple(map(sum, zip(*q))), 1 / len(q))
        if dot(face_normal(q), sub(c, center)) < 0: q, uv = q[::-1], uv[::-1]
        res.append((q, uv))
    return res

def put(polys, xf, color, tex=None, mode='lit', closed=True):
    for q, uv in polys:
        add_static([xf.p(p) for p in q], uv if tex is not None else None, tex, color, mode, closed=closed)

# ------------------------------------------------------------------ plants
HEARTH = 10
GREENS = [rgb(c) for c in (0x2f6e34, 0x3f8a3a, 0x5aa848, 0x4b9a3c)]
_leaf_n = [0]
LEAF = [[(0, 0, 0), (.5, .45, .15), (0, 1, 0)], [(0, 0, 0), (0, 1, 0), (-.5, .45, .15)]]
def leaf(parent, x, y, z, ln, yaw, pitch, roll=0, wide=.6):
    col = GREENS[_leaf_n[0] % 4]; _leaf_n[0] += 1
    xf = parent * Xf.of((x, y, z), (pitch, yaw, roll), (ln * wide, ln, ln), order='YXZ')
    for tri in LEAF: add_static([xf.p(p) for p in tri], None, None, col)
def rnd(a, b): return a + random.random() * (b - a)

def pot(x, y, z, r, h):
    g = Xf.of((x, y, z))
    prof = [(0, 0), (r * .72, 0), (r, h * .85), (r, h * .85)]
    put(outward(lathe(prof, 8), (0, h * .5, 0)), g, rgb(0xb5653a))
    put(outward(cylinder(r * 1.12, r * 1.08, h * .16, 8), (0, 0, 0)), g * Xf.of((0, h * .92, 0)), rgb(0x8e4a2a))
    return g

def catmull(pts):
    pts = [tuple(p) for p in pts]; l = len(pts)
    def at(t):
        p = (l - 1) * t; i = int(math.floor(p)); w = p - i
        if i >= l - 1: i, w = l - 2, 1.0
        p0 = pts[i - 1] if i > 0 else sub(mul(pts[0], 2), pts[1])
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < l else sub(mul(pts[l - 1], 2), pts[l - 2])
        d = lambda a, b: dot(sub(a, b), sub(a, b)) ** .25
        dt0, dt1, dt2 = d(p0, p1), d(p1, p2), d(p2, p3)
        if dt1 < 1e-4: dt1 = 1
        if dt0 < 1e-4: dt0 = dt1
        if dt2 < 1e-4: dt2 = dt1
        out = []
        for k in range(3):
            x0, x1, x2, x3 = p0[k], p1[k], p2[k], p3[k]
            t1 = ((x1 - x0) / dt0 - (x2 - x0) / (dt0 + dt1) + (x2 - x1) / dt1) * dt1
            t2 = ((x2 - x1) / dt1 - (x3 - x1) / (dt1 + dt2) + (x3 - x2) / dt2) * dt1
            c2 = -3 * x1 + 3 * x2 - 2 * t1 - t2; c3 = 2 * x1 - 2 * x2 + t1 + t2
            out.append(x1 + t1 * w + c2 * w * w + c3 * w * w * w)
        return tuple(out)
    samples = [at(i / 400) for i in range(401)]
    cum = [0.0]
    for a, b in zip(samples, samples[1:]): cum.append(cum[-1] + length(sub(b, a)))
    total = cum[-1]
    def at_len(u):
        target = u * total
        for i in range(1, len(cum)):
            if cum[i] >= target:
                k = (target - cum[i - 1]) / max(1e-9, cum[i] - cum[i - 1])
                return add(samples[i - 1], mul(sub(samples[i], samples[i - 1]), k))
        return samples[-1]
    return at_len, total

STEM = rgb(0x35552a)
def ivy(pts):
    at, total = catmull(pts)
    # the page's 0.35-thick tube is under a pixel here: a thin ribbon facing the camera reads the same
    segs = 10
    P = [at(i / segs) for i in range(segs + 1)]
    for a, b in zip(P, P[1:]):
        side = norm(cross(sub(b, a), sub(CAM, a)))
        w = .45
        add_static([add(a, mul(side, -w)), add(b, mul(side, -w)), add(b, mul(side, w)), add(a, mul(side, w))], None, None, STEM)
    steps = int(total // 3.2)
    for i in range(1, steps):
        p = at(i / steps); side = 1 if i % 2 else -1
        leaf(Xf(), p[0], p[1], p[2] + .4, rnd(3.6, 5.4), 0, -.25, side * rnd(1.7, 2.5), .75)

def shade_box(xf, w, h, d, col, mode='lit'):
    for pts, uvs in box_faces(w, h, d):
        add_static([xf.p(v) for v in pts], None, None, rgb(col) if isinstance(col, int) else col, mode, closed=True)

def wall_lantern(x, y, z):
    """an iron lantern hanging off a bracket, with a warm glow inside"""
    iron = 0x2a2a30
    shade_box(Xf.of((x + 3, y + 9, z - 1)), 7, 1, 1, iron)              # bracket arm
    shade_box(Xf.of((x + 6, y + 7.5, z - 1)), .6, 3, .6, iron)          # hook
    shade_box(Xf.of((x + 6, y, z)), 6, 9, 6, (1, .78, .4), 'basic')     # the glow
    for sx in (-1, 1):
        for sz in (-1, 1):
            shade_box(Xf.of((x + 6 + sx * 3, y, z + sz * 3)), .8, 9.4, .8, iron)   # corner posts
    shade_box(Xf.of((x + 6, y - 5, z)), 7.4, 1.2, 7.4, iron)            # base
    put(outward(lathe([(0, 0), (5.4, 0), (0, 4)], 4), (0, 1, 0)), Xf.of((x + 6, y + 4.6, z), (0, math.pi / 4, 0)), rgb(iron))   # roof

def wall_torch(x, y, z, s=1):
    """an iron sconce with a burning torch"""
    S = Xf.of((x, y, z)) * Xf.of(scale=(s, s, s)) * Xf.of((-x, -y, -z))
    iron = 0x2a2a30
    shade_box(S * Xf.of((x, y - 4, z - 2)), 2.4, 9, 1.2, iron)               # wall plate
    shade_box(S * Xf.of((x - 1, y, z + 1.5), (0, 0, .25)), 1.6, 9, 1.6, rgb(0x5a3a22))   # torch stick
    put(outward(cylinder(2.6, 1.6, 2.6, 6)), S * Xf.of((x - 2.2, y + 4.6, z + 1.5)), rgb(iron))   # cup
    for w, h, col in ((3.6, 8, 0xff8a2a), (2.2, 5.5, 0xffd84a)):         # flame: two layered diamonds
        q = [(0, h, 0), (-w / 2, h * .35, 0), (0, 0, 0), (w / 2, h * .35, 0)]
        add_static([S.p(add(v, (x - 2.2, y + 5.6, z + 2 + (h < 7) * .3))) for v in q], None, None, rgb(col), 'basic')

def banner(x, top, z, cloth, trim):
    """a hanging pennant: rod with gold knobs, gold border, pointed foot with a fringe, flame emblem"""
    w, h, tip = 14, 20, 6
    z1, z2, z3 = z + .1, z + .2, z + .3
    shade_box(Xf.of((x, top + .9, z + .4)), w + 3, 1.1, 1.1, 0x6a4424)                 # rod
    for sx in (-1, 1): shade_box(Xf.of((x + sx * (w / 2 + 2), top + .9, z + .4)), 1.8, 1.8, 1.8, trim)   # knobs
    for sx in (-1, 1): add_static([(x + sx * 1.5, top + 1.4, z + .2), (x, top + 4.5, z + .2), (x + sx * .9, top + 1.4, z + .2)][::sx], None, None, rgb(0x6a4424))  # cord
    L, R, B = x - w / 2, x + w / 2, top - h
    add_static([(L, top, z), (L, B, z), (R, B, z), (R, top, z)], None, None, rgb(cloth))
    add_static([(L, B, z), (x, B - tip, z), (R, B, z)], None, None, rgb(cloth))
    b = 1.1   # gold border down both sides and along the pointed foot
    add_static([(L, top, z1), (L, B, z1), (L + b, B, z1), (L + b, top, z1)], None, None, rgb(trim))
    add_static([(R - b, top, z1), (R - b, B, z1), (R, B, z1), (R, top, z1)], None, None, rgb(trim))
    add_static([(L, B, z1), (x, B - tip, z1), (x, B - tip + b * 1.4, z1), (L + b, B + .2, z1)], None, None, rgb(trim))
    add_static([(x, B - tip + b * 1.4, z1), (x, B - tip, z1), (R, B, z1), (R - b, B + .2, z1)], None, None, rgb(trim))
    add_static([(L, top, z1), (L, top - 1.2, z1), (R, top - 1.2, z1), (R, top, z1)], None, None, rgb(trim))
    for i in range(9):   # fringe hanging off the foot
        t = i / 8; px = L + (R - L) * t; py = B - tip * (1 - abs(2 * t - 1))
        add_static([(px - .6, py, z2), (px, py - 2, z2), (px + .6, py, z2)], None, None, rgb(trim))
    cy = top - h * .45                                                                # flame emblem
    for s_, col, zz in ((1, trim, z2), (.55, 0xfff1d6, z3)):
        add_static([(x, cy + 5.5 * s_, zz), (x - 3.2 * s_, cy - .8 * s_, zz), (x, cy - 4.4 * s_, zz), (x + 3.2 * s_, cy - .8 * s_, zz)], None, None, rgb(col))
    for sx in (-1, 1):                                                                # little wings of scrollwork under it
        add_static([(x + sx * 1.5, cy - 5.6, z2), (x + sx * 5, cy - 4.6, z2), (x + sx * 5.2, cy - 5.4, z2), (x + sx * 1.5, cy - 6.4, z2)][::sx], None, None, rgb(trim))

def present(pos, size, yaw, box_col, ribbon_col):
    """a wrapped box: ribbon round both ways and a bow on top. Shaded by hand (unlit) so it reads in the dark corner."""
    w, h, d = size
    xf = Xf.of((pos[0], pos[1] + h / 2, pos[2]), (0, yaw, 0))
    sun = norm((-.35, .85, .55))
    def shaded(polys, x, col):
        for q, uv in outward(polys):
            P = [x.p(v) for v in q]
            k = .5 + .5 * max(0, dot(face_normal(P), sun))
            add_static(P, None, None, tuple(c * k for c in rgb(col)), 'decor', closed=True)
    shaded(box_faces(w, h, d), xf, box_col)
    rw = min(w, d) * .16
    shaded(box_faces(w + .2, h + .2, rw), xf, ribbon_col)
    shaded(box_faces(rw, h + .2, d + .2), xf, ribbon_col)
    for side in (-1, 1):   # bow loops
        shaded(box_faces(rw * 1.6, rw * 1.1, rw * 2.2), xf * Xf.of((side * rw * 1.1, h / 2 + rw * .5, 0), (0, 0, side * .6)), ribbon_col)

def presents():
    """a little pile under the Christmas tree, around its pot"""
    present((63, HEARTH, 16), (13, 9.5, 11), .3, 0xd84040, 0xffd84a)
    present((92, HEARTH, 16), (9.5, 8.5, 9), -.4, 0x4fae46, 0xe03a3a)
    present((78, HEARTH, 21.5), (9, 6.5, 6), .12, 0xf6efe2, 0x3f8a3a)
    present((63, HEARTH + 9.5, 16), (7, 5, 6.5), -.3, 0xf0c040, 0xd03a3a)

def christmas_tree(pot_xf, soil_y, s=1.5):
    """in the right-hand pot: three stacked tiers, a few baubles and a star (laid out at 1x from y=14, then scaled by s)"""
    g = pot_xf * Xf.of((0, soil_y, 0)) * Xf.of(scale=(s, s, s)) * Xf.of((0, -14, 0))
    tiers = [(14, 11, 16, 0x2f6e34), (25, 8.5, 14, 0x3f8a3a), (35, 6, 12, 0x2f6e34)]   # base y, radius, height, colour
    put(outward(cylinder(1.2, 1.4, 3, 6)), g * Xf.of((0, 14.5, 0)), rgb(0x5a3a22))       # trunk above the soil
    for y, r, h, col in tiers:
        put(outward(lathe([(0, 0), (r, 0), (0, h)], 9), (0, h / 3, 0)), g * Xf.of((0, y, 0), (0, y * .07, 0)), rgb(col))
    baubles = [(0xe03a3a, 0, .92, 1), (0xffd84a, 0, .05, 1), (0xffffff, 0, .78, 2), (0xe03a3a, 0, .18, 2), (0xffd84a, 0, .97, 3),
               (0xffd84a, 1, .88, 1), (0xe03a3a, 1, .1, 1), (0xffffff, 1, .0, 2), (0xe03a3a, 2, .92, 1), (0xffffff, 2, .1, 1)]
    for col, ti, a, k in baubles:
        y, r, h, _ = tiers[ti]
        t = .18 + .22 * k                          # how far up the tier
        ang = (a - .5) * 1.9                       # spread over the side facing the room
        rr = r * (1 - t) + .5
        c = (rr * math.sin(ang), y + t * h, rr * math.cos(ang) + 1.2)
        put(outward(box_faces(2.3, 2.3, 2.3)), g * Xf.of(c, (.6, ang, .6)), rgb(col), mode='decor')   # bright, but only while the fire is
    top = tiers[-1][0] + tiers[-1][2] + 1.2
    for rot in (0, math.pi / 4):                   # a glowing star: two crossed diamonds
        q = [(0, top + 2.4, 0), (-1.6, top, 0), (0, top - 2.4, 0), (1.6, top, 0)]
        xf = g * Xf.of((0, top, .4), (0, 0, rot)) * Xf.of((0, -top, 0))
        add_static([xf.p(v) for v in q], None, None, rgb(0xffd84a), 'decor')

def plants():
    fern = pot(-104, HEARTH, 4, 8, 13)
    for i in range(26):
        leaf(fern, 0, 12.5, 0, rnd(13, 21), i / 26 * math.pi * 2 + rnd(-.15, .15), rnd(.5, 1.25), 0, .42)
    for i in range(8): leaf(fern, 0, 12.5, 0, rnd(10, 14), rnd(0, 6.3), rnd(.1, .4), 0, .5)
    tall = pot(76, HEARTH, 14, 7, 15)
    for i in range(14):
        leaf(tall, rnd(-1.5, 1.5), 14, rnd(-1.5, 1.5), rnd(22, 36), rnd(0, math.pi * 2), rnd(.05, .38), rnd(-.1, .1), .3)
    ivy([[-58, 110.5, 4], [-68, 110, 9.5], [-73, 102, 10.5], [-70, 88, 10], [-75, 74, 9], [-72, 62, 8]])
    ivy([[-64, 110.5, 6], [-66, 104, 10.5], [-63, 94, 11], [-66, 84, 10.5]])
    small = pot(56, MANTEL_TOP, -4, 4.5, 7)
    for i in range(9): leaf(small, 0, 6.8, 0, rnd(5, 8), i / 9 * math.pi * 2, rnd(.6, 1.2), 0, .6)
    ivy([[58, MANTEL_TOP + 6, 0], [61, MANTEL_TOP + 2, 9.5], [63, 100, 10.5], [60, 90, 10.5], [64, 80, 10]])
    ivy([[53, MANTEL_TOP + 6, 0], [52, MANTEL_TOP + 1, 9.5], [50, 102, 10.5]])
# plants()
# wall_lantern(-101, 70, -3)
# wall_torch(97, 62, -12, 1.8)
banner(-77, 84, -18.3, 0x3a4c94, 0xe0b048)
banner(77, 84, -18.3, 0x3a4c94, 0xe0b048)

# ------------------------------------------------------------------ throwable things (drawn with the DS's own lights)
ITEMS = {}       # type -> dict(parts=[...], r=radius, home=(x,y,z) or None)
def item_part(parts, polys, tex=None, color=(1, 1, 1), lit=True, cull='back', alpha=31, emis=(0, 0, 0), nrms=None):
    parts.append(dict(polys=polys, tex=tex, color=color, lit=lit, cull=cull, alpha=alpha, emis=emis, nrms=nrms))

def make_log():
    parts = []
    log = bbtex_by('log')
    xf = Xf.of(rot=(0, 0, math.pi / 2))
    item_part(parts, [([xf.p(p) for p in q], uv) for q, uv in outward(cylinder(3.4, 3.4, 18, 7))], log)
    return dict(parts=parts, r=3.4)

def make_twigs():
    parts = []
    dark, gold = bbtex_by('dark_wood'), bbtex_by('gold')
    polys = []
    for i in range(5):
        xf = Xf.of((0, (i % 2) * 1.1, 0), (math.pi / 2 + (random.random() - .5) * .5, 0, math.pi / 2 + (i - 2) * .18))
        polys += [([xf.p(p) for p in q], uv) for q, uv in box_faces(1, 15, 1)]
    item_part(parts, polys, dark)
    item_part(parts, [(q, uv) for q, uv in box_faces(1.4, 3, 3)], gold)
    return dict(parts=parts, r=2)

def make_paper():
    t = (1 + 5 ** .5) / 2
    v = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    v = [mul(norm(p), 3.4) for p in v]
    v = [(p[0], p[1] * .85, p[2] * 1.1) for p in v]
    idx = [0, 11, 5, 0, 5, 1, 0, 1, 7, 0, 7, 10, 0, 10, 11, 1, 5, 9, 5, 11, 4, 11, 10, 2, 10, 7, 6, 7, 1, 8, 3, 9, 4, 3, 4, 2, 3, 2, 6, 3, 6, 8, 3, 8, 9, 4, 9, 5, 2, 4, 11, 6, 2, 10, 8, 6, 7, 9, 8, 1]
    polys = outward([([v[idx[i]], v[idx[i + 1]], v[idx[i + 2]]], [(0, 0)] * 3) for i in range(0, 60, 3)])
    parts = []; item_part(parts, polys, None, rgb(0xf3e6c4))
    return dict(parts=parts, r=3)

def make_fairy_bottle(rim=0x5d9ccc, base=0x5aa0c8, glass=0xcdeef8):
    parts = []
    body = Xf.of(rot=(0, 0, -.35), scale=(1.45, 1.45, 1.45))
    prof = [(0, -5), (3.1, -5), (3.6, -4.3), (3.8, .8), (2.5, 3.1), (1.55, 3.7), (1.5, 5.1), (1.95, 5.4), (1.95, 5.9), (0, 5.9)]
    shell = outward(lathe(prof, 8), (0, .5, 0))
    rimxf = body * Xf.of(scale=(1.08, 1.08, 1.08))
    item_part(parts, [([rimxf.p(p) for p in q], uv) for q, uv in shell], None, rgb(rim), lit=False, cull='front')
    wxf = body * Xf.of((0, -4.4, 0))
    item_part(parts, [([wxf.p(p) for p in q], uv) for q, uv in outward(cylinder(3.3, 3.0, .9, 10))], None, rgb(base))
    cxf = body * Xf.of((0, 6.3, 0))
    item_part(parts, [([cxf.p(p) for p in q], uv) for q, uv in outward(cylinder(1.75, 1.4, 2.6, 8))], None, rgb(0xa87a48))
    # the glass goes last: it is see-through (the fairy is drawn by the game, between the two)
    item_part(parts, [([body.p(p) for p in q], uv) for q, uv in shell], None, rgb(glass), alpha=16, emis=rgb(0x22404a), cull='none')
    return dict(parts=parts, r=7.3)

def make_pear(kind):
    els = pear_parts[kind]
    polys = []
    for el in els:
        for pts, uvs, ti, closed in element_polys(el): polys.append((pts, uvs, ti, closed))
    lo, hi = bbox([p for q in polys for p in q[0]])
    c = mul(add(lo, hi), .5)
    parts = []
    by_tex = {}
    for pts, uvs, ti, closed in polys:
        by_tex.setdefault(ti, []).append(([sub(p, c) for p in pts], uvs))
    for ti, ps in by_tex.items():
        item_part(parts, ps, bbtex(ti), cull='back' if all(True for _ in ps) else 'none')
    return dict(parts=parts, r=(hi[1] - lo[1]) / 2, home=c)

def make_ocarina():
    """the clay ocarina from the mantel: same shapes as the page, scale baked in; its tilt is the item's rest rotation"""
    S = Xf.of(scale=(2.45, 2.45, 2.45))
    glaze = rgb(0x4a4ad0)
    parts = []
    body = S * Xf.of(scale=(2.1, 1, 1.1))
    item_part(parts, [([body.p(p) for p in q], uv) for q, uv in sphere(3, 8, 6)], None, glaze)
    polys = []
    for (w, h, d), pos, col in (((2.2, 3, 2), (-1.5, 2.6, 0), glaze), ((2.4, .8, 2.2), (-1.3, 3.4, 0), rgb(0xf2ead8))):
        xf = S * Xf.of(pos, (0, 0, .25))
        item_part(parts, [([xf.p(p) for p in pts], uvs) for pts, uvs in box_faces(w, h, d)], None, col)
    holes = []
    for hx, hz in [(-2.5, 2.9), (0, 3.2), (2.5, 2.9), (4.4, 2.2), (-.8, 2.8)]:
        c = (hx, .6, hz); n = norm(sub((hx * 1.4, 1.2, hz * 3), c))
        a = norm(cross(n, (0, 1, 0))); b = cross(n, a); r = .45
        q = [add(c, add(mul(a, r * math.cos(t)), mul(b, r * math.sin(t)))) for t in (0, math.pi / 2, math.pi, 3 * math.pi / 2)]
        holes.append(([S.p(add(p, mul(n, .05))) for p in q], [(0, 0)] * 4))
    item_part(parts, holes, None, rgb(0x14102a), lit=False, cull='none')
    return dict(parts=parts, r=3 * 2.45, home=(-28, MANTEL_TOP + 3 * 2.45, -6))

def make_glb_item(name, size, texsize=64, rot=(0, 0, 0)):
    """a model brought in with import_glb.py: scaled so its largest side is `size` units, centred on its box"""
    d = json.load(open(SRC / (name + '.json')))
    R = Xf.of(rot=rot)
    allp = [R.p(tuple(v[:3])) for part in d['parts'] for t in part['tris'] for v in t]
    lo, hi = bbox(allp); c = mul(add(lo, hi), .5); k = size / max(sub(hi, lo))
    xf = Xf.of(scale=(k, k, k)) * Xf.of(mul(c, -1)) * R
    parts = []
    for part in d['parts']:
        tex = None
        if part['texture']:
            ts = texsize if not part['cut'] else texsize // 2
            img = Image.open(SRC / part['texture'])
            if part['cut'] and img.mode != 'RGBA':   # cut-out drawn on white with no alpha: key the white out
                img = img.convert('RGBA')
                img.putdata([(r, g, b_, 0 if min(r, g, b_) > 200 else 255) for r, g, b_, _ in img.getdata()])
            tex = TEX.add(name + '_' + part['name'], img, cut=part['cut'], size=(ts, ts))
        polys = [([xf.p(tuple(v[:3])) for v in t], [(v[3], v[4]) for v in t]) for t in part['tris']]
        col = tuple(part['color']) if tex is None else (1, 1, 1)
        item_part(parts, polys, tex, col, cull='none' if part['double'] else 'back')
    return dict(parts=parts, r=(hi[1] - lo[1]) * k / 2)

# ---- more throwables: small original props, flat shaded like the plants
def solid(parts, polys, xf, color, tex=None, lit=True, cull='back'):
    item_part(parts, [([xf.p(p) for p in q], uv) for q, uv in polys], tex, color, lit=lit, cull=cull)
def boxp(w, h, d): return box_faces(w, h, d)
def lathep(prof, segs, mid=0): return outward(lathe(prof, segs), (0, mid, 0))

def make_pinecone():
    parts = []
    prof = [(0, -5.6), (2.2, -5), (1.6, -4.1), (3.2, -3), (2.2, -2), (3.6, -.8), (2.4, .2), (3.4, 1.4), (2, 2.4), (2.6, 3.4), (1, 4.4), (0, 5)]
    solid(parts, lathep(prof, 7), Xf.of(rot=(0, 0, math.pi / 2)), rgb(0x7a4a2a))
    return dict(parts=parts, r=3.4)

def make_acorn():
    parts = []
    solid(parts, lathep([(0, -3.2), (1.6, -2.6), (2.4, -1), (2.4, .6), (0, .6)], 7, -1), Xf(), rgb(0xb98042))
    solid(parts, lathep([(0, .2), (2.7, .4), (2.6, 1.4), (1.4, 2.2), (0, 2.3)], 7, 1.2), Xf(), rgb(0x6b4a2a))
    solid(parts, boxp(.5, 1.4, .5), Xf.of((0, 2.9, 0)), rgb(0x4a3020))
    return dict(parts=parts, r=2.6)

def make_apple():
    parts = []
    prof = [(0, -3.4), (2.2, -3.1), (3.6, -1.6), (3.9, .3), (3.3, 2.2), (1.4, 3.1), (0, 2.5)]
    solid(parts, lathep(prof, 8), Xf(), rgb(0xc8302a))
    solid(parts, boxp(.45, 2, .45), Xf.of((0, 3.2, 0), (0, 0, .25)), rgb(0x4a3020))
    solid(parts, [([(0, 0, 0), (1.2, .5, .2), (2.6, 0, 0), (1.2, -.4, -.2)], [(0, 0)] * 4)], Xf.of((.3, 3.6, 0), (0, .4, .3)), rgb(0x4b9a3c), cull='none')
    return dict(parts=parts, r=3.4)

def make_candle():
    parts = []
    solid(parts, outward(cylinder(1.6, 1.7, 9, 8)), Xf(), rgb(0xf1e6c8))
    solid(parts, outward(cylinder(1.75, 1.75, .6, 8)), Xf.of((0, 4.2, 0)), rgb(0xe2cf9e))
    solid(parts, boxp(.3, 1.2, .3), Xf.of((0, 5, 0)), rgb(0x201810))
    solid(parts, [([(-.6, 5.6, 0), (0, 5.3, 0), (.6, 5.6, 0), (0, 7.4, 0)], [(0, 0)] * 4)], Xf(), rgb(0xffb347), lit=False, cull='none')
    return dict(parts=parts, r=4.5)

def make_book():
    parts = []
    cover = rgb(0x8a2a3a)
    solid(parts, boxp(9, .5, 12), Xf.of((0, -1, 0)), cover)
    solid(parts, boxp(9, .5, 12), Xf.of((0, 1, 0)), cover)
    solid(parts, boxp(.6, 2.5, 12), Xf.of((-4.5, 0, 0)), cover)
    solid(parts, boxp(8.4, 1.5, 11.4), Xf.of((.1, 0, 0)), rgb(0xf3e6c4))
    solid(parts, boxp(9.1, .55, 1), Xf.of((0, 1.05, -3)), rgb(0xffb347))
    return dict(parts=parts, r=1.25)

def make_mushroom():
    parts = []
    solid(parts, outward(cylinder(1.1, 1.5, 4, 6)), Xf.of((0, -1, 0)), rgb(0xefe2c6))
    solid(parts, lathep([(0, .8), (3.9, .8), (3.8, 1.6), (2.8, 3), (0, 3.6)], 8, 1.5), Xf(), rgb(0xd0402e))
    for a, y in ((0, 2.7), (2.1, 2.3), (4.2, 2.3), (1, 1.6), (3.2, 1.6), (5.3, 1.6)):
        rr = 2.2 if y > 2.5 else 3.3
        c = (rr * math.sin(a), y, rr * math.cos(a)); n = norm((c[0], 1.4 if y > 2.5 else .6, c[2]))
        u = norm(cross(n, (0, 1, 0)) if abs(n[1]) < .95 else (1, 0, 0)); v = cross(n, u); s = .5
        q = [add(add(c, mul(n, .12)), add(mul(u, s * math.cos(t)), mul(v, s * math.sin(t)))) for t in (0, 1.57, 3.14, 4.71)]
        solid(parts, [(q, [(0, 0)] * 4)], Xf(), rgb(0xfff1d6), lit=False, cull='none')
    return dict(parts=parts, r=2.4)

def make_marshmallow():
    parts = []
    solid(parts, boxp(9, .6, .6), Xf.of((-2.5, 0, 0)), rgb(0x8a5a30))
    solid(parts, outward(cylinder(2.3, 2.3, 3.6, 8)), Xf.of((3.6, 0, 0), (0, 0, math.pi / 2)), rgb(0xfbe9ee))
    solid(parts, outward(cylinder(2.35, 2.35, 1, 8)), Xf.of((5.2, 0, 0), (0, 0, math.pi / 2)), rgb(0xd9a066))   # toasted end
    return dict(parts=parts, r=2.3)

def make_crate():
    parts = []
    wood = bbtex_by('dark_wood')
    solid(parts, boxp(8, 8, 8), Xf(), (1, 1, 1), tex=wood)
    for y in (-3.6, 3.6):
        solid(parts, boxp(8.3, .9, 8.3), Xf.of((0, y, 0)), rgb(0x5a3a22))
    return dict(parts=parts, r=4)

def make_sock():
    parts = []
    red, white = rgb(0xc04848), rgb(0xf6efe2)
    solid(parts, boxp(3, 6, 2.2), Xf.of((0, 1.5, 0)), red)
    solid(parts, boxp(3.3, 1.6, 2.5), Xf.of((0, 5, 0)), white)
    solid(parts, boxp(3, 1.2, 2.25), Xf.of((0, 2, 0)), white)
    solid(parts, boxp(5, 2.6, 2.2), Xf.of((1, -2.4, 0)), red)
    solid(parts, boxp(1.4, 2.7, 2.3), Xf.of((3.2, -2.4, 0)), white)
    return dict(parts=parts, r=3.7)

def make_scroll():
    parts = []
    solid(parts, outward(cylinder(1.5, 1.5, 10, 8)), Xf.of(rot=(0, 0, math.pi / 2)), rgb(0xe9d8a6))
    for x in (-5.4, 5.4):
        solid(parts, outward(cylinder(1.9, 1.9, .8, 8)), Xf.of((x, 0, 0), (0, 0, math.pi / 2)), rgb(0x6b4a2a))
    solid(parts, outward(cylinder(1.62, 1.62, 1.2, 8)), Xf.of(rot=(0, 0, math.pi / 2)), rgb(0xb8323a))
    return dict(parts=parts, r=1.9)

def make_potato():
    """a lumpy russet: a squashed sphere with its vertices nudged, and a few dark eyes"""
    parts = []
    rng = random.Random(11)
    bumps = {}
    def lump(p):
        k = (round(p[0], 3), round(p[1], 3), round(p[2], 3))
        if k not in bumps: bumps[k] = 1 + (rng.random() - .5) * .22
        return mul(p, bumps[k])
    body = [([lump(p) for p in q], uv) for q, uv in sphere(3, 8, 6)]
    xf = Xf.of(scale=(1.65, 1.0, 1.15))
    solid(parts, outward(body), xf, rgb(0xb08850))
    eyes = []
    for a, y in ((.4, .9), (1.9, -.6), (3.3, 1.3), (4.6, .2), (5.6, -1.1)):
        c = (3 * math.sin(a) * math.sqrt(max(0, 1 - (y / 3) ** 2)), y, 3 * math.cos(a) * math.sqrt(max(0, 1 - (y / 3) ** 2)))
        n = norm(c); u = norm(cross(n, (0, 1, 0))); v = cross(n, u); s = .32
        eyes.append(([xf.p(add(mul(n, 3.25), add(mul(u, s * math.cos(t)), mul(v, s * math.sin(t))))) for t in (0, 1.57, 3.14, 4.71)], [(0, 0)] * 4))
    item_part(parts, eyes, None, rgb(0x4a3020), lit=False, cull='none')
    return dict(parts=parts, r=3.1)

def make_guitar():
    """a small acoustic guitar: figure-eight body (two overlapping bulbs), sound hole, neck, headstock"""
    parts = []
    bulbs = [((0, -3.0), 4.6), ((0, 2.6), 3.6)]
    c0 = (0, -.2)   # inside both bulbs, so the outline fans out cleanly from here
    def ray(th):
        dx, dy = math.cos(th), math.sin(th); best = 0
        for (cx, cy), r in bulbs:
            ox, oy = c0[0] - cx, c0[1] - cy
            b = ox * dx + oy * dy; cc = ox * ox + oy * oy - r * r
            best = max(best, -b + math.sqrt(max(0, b * b - cc)))
        return (c0[0] + dx * best, c0[1] + dy * best)
    N = 20
    ring = [ray(i / N * 2 * math.pi) for i in range(N)]
    T = 1.1
    top = [((c0[0], c0[1], T), ring[i] + (T,), ring[(i + 1) % N] + (T,)) for i in range(N)]
    back = [((c0[0], c0[1], -T), ring[(i + 1) % N] + (-T,), ring[i] + (-T,)) for i in range(N)]
    sides = [(ring[i] + (T,), ring[i] + (-T,), ring[(i + 1) % N] + (-T,), ring[(i + 1) % N] + (T,)) for i in range(N)]
    tilt = Xf.of(rot=(0, 0, -.55))
    fix = lambda polys, ctr: [(list(q), [(0, 0)] * len(q)) for q in polys]
    solid(parts, outward(fix(top, 0), (0, -.2, 0)), tilt, rgb(0xd9a45a))
    solid(parts, outward(fix(back, 0), (0, -.2, 0)), tilt, rgb(0x9a5a2c))
    solid(parts, outward(fix(sides, 0), (0, -.2, 0)), tilt, rgb(0x7a4424))
    hole = [((1.3 * math.cos(t), 1.3 + 1.3 * math.sin(t), T + .06)) for t in [i / 6 * 2 * math.pi for i in range(6)]]
    item_part(parts, [([tilt.p(hole[0]), tilt.p(hole[1]), tilt.p(hole[2]), tilt.p(hole[3])], [(0, 0)] * 4),
                      ([tilt.p(hole[0]), tilt.p(hole[3]), tilt.p(hole[4]), tilt.p(hole[5])], [(0, 0)] * 4)], None, rgb(0x1a1008), lit=False, cull='none')
    solid(parts, boxp(1.3, 9.5, .9), tilt * Xf.of((0, 10.4, .3)), rgb(0x5a3a22))
    solid(parts, boxp(1.9, 2.8, .7), tilt * Xf.of((0, 16.4, .2)), rgb(0x3a2416))
    solid(parts, boxp(2.6, .6, .5), tilt * Xf.of((0, -4.2, T + .2)), rgb(0x3a2416))
    return dict(parts=parts, r=2.2)

def extrude(outline, ctr, T, cols):
    """a flat shape (outline fans cleanly from ctr) with thickness 2T; cols = (front, back, side)"""
    N = len(outline); polys = {'f': [], 'b': [], 's': []}
    for i in range(N):
        a, b = outline[i], outline[(i + 1) % N]
        polys['f'].append(([(ctr[0], ctr[1], T), a + (T,), b + (T,)], [(0, 0)] * 3))
        polys['b'].append(([(ctr[0], ctr[1], -T), b + (-T,), a + (-T,)], [(0, 0)] * 3))
        polys['s'].append(([a + (T,), a + (-T,), b + (-T,), b + (T,)], [(0, 0)] * 4))
    return [(outward(polys[k], (ctr[0], ctr[1], 0)), c) for k, c in zip('fbs', cols)]

def make_gem():
    parts = []
    stone = rgb(0x8a8a96)
    solid(parts, boxp(6, 1.4, 6), Xf.of((0, -5.3, 0)), stone)
    solid(parts, boxp(3.8, 6, 3.8), Xf.of((0, -1.6, 0)), stone)
    solid(parts, boxp(5.4, 1.2, 5.4), Xf.of((0, 1.9, 0)), stone)
    o = [(0, 4.2, 0), (2, 0, 0), (0, 0, 2), (-2, 0, 0), (0, 0, -2), (0, -2.2, 0)]
    tris = [(0, 1, 2), (0, 2, 3), (0, 3, 4), (0, 4, 1), (5, 2, 1), (5, 3, 2), (5, 4, 3), (5, 1, 4)]
    solid(parts, outward([([o[a], o[b], o[c]], [(0, 0)] * 3) for a, b, c in tris]), Xf.of((0, 5, 0), (0, .4, 0)), rgb(0x40e070), lit=False)
    return dict(parts=parts, r=5.5)

def make_chest(open_=True):
    """plank chest with gold trim, lid thrown open on a heap of coins"""
    parts = []
    wood, dark, gold, gold_d = rgb(0x6a2c14), rgb(0x3a160a), rgb(0xe8b030), rgb(0xa87818)
    W, H, D = 10, 5.4, 7
    by = -1.6                                                  # body centre
    solid(parts, boxp(W, H, D), Xf.of((0, by, 0)), wood)
    for y in (-1.2, .6):                                        # plank seams on the front and sides
        solid(parts, boxp(W + .1, .25, D + .1), Xf.of((0, by + y, 0)), dark)
    for sx in (-1, 1):
        for sz in (-1, 1):                                      # gold corner posts
            solid(parts, boxp(1.1, H + .2, 1.1), Xf.of((sx * (W / 2 - .45), by, sz * (D / 2 - .45))), gold)
        solid(parts, boxp(.9, H + .25, D + .25), Xf.of((sx * 2.4, by, 0)), gold)   # bands round the body
    solid(parts, boxp(W + .3, .8, D + .3), Xf.of((0, by + H / 2 - .3, 0)), gold)     # top rim
    solid(parts, boxp(W + .3, .7, D + .3), Xf.of((0, by - H / 2 + .3, 0)), gold_d)   # foot
    solid(parts, boxp(2.2, 2.4, .5), Xf.of((0, by + .7, D / 2 + .15)), gold)          # lock plate
    solid(parts, boxp(.5, 1, .2), Xf.of((0, by + .5, D / 2 + .45)), rgb(0x2a1a0a), lit=False)
    top = by + H / 2
    if open_:   # coins heaped inside
        solid(parts, boxp(W - 1.2, .9, D - 1.2), Xf.of((0, top + .1, 0)), gold, lit=False)
        rnd_ = random.Random(7)
        for i in range(14):
            x, z = rnd_.uniform(-3.8, 3.8), rnd_.uniform(-2.6, 2.6)
            h = .9 - .12 * (abs(x) + abs(z))
            solid(parts, outward(cylinder(.9, .9, .3, 6)), Xf.of((x, top + .6 + max(0, h), z), (rnd_.uniform(-.5, .5), 0, rnd_.uniform(-.5, .5))),
                  rgb(0xffd860) if i % 2 else rgb(0xf0b838), lit=False)
    # the lid: a half-barrel hinged at the back, swung open
    R = D / 2
    semi = [(R * math.cos(t), R * math.sin(t)) for t in [i / 6 * math.pi for i in range(7)]]
    hinge = Xf.of((0, top, -R), (-1.25 if open_ else 0, 0, 0)) * Xf.of((0, 0, R)) * Xf.of(rot=(0, math.pi / 2, 0))
    def lid_piece(r, T, x, cols):
        out = [(px * r / R, py * r / R) for px, py in semi]
        for polys, col in extrude(out, (0, r * .3), T, cols):
            item_part(parts, [([(hinge * Xf.of((0, 0, x))).p(v) for v in q], uv) for q, uv in polys], None, col)
    lid_piece(R, W / 2, 0, (wood, wood, wood))
    for x in (-2.4, 2.4): lid_piece(R + .25, .45, x, (gold, gold, gold))
    for x in (-W / 2 + .45, W / 2 - .45): lid_piece(R + .2, .55, x, (gold, gold, gold))
    return dict(parts=parts, r=3.5)

def make_crystal():
    """a long hexagonal green crystal with a raised front table and bevelled edges"""
    parts = []
    O = [(0, 5.6), (2.7, 2.7), (2.7, -2.7), (0, -5.6), (-2.7, -2.7), (-2.7, 2.7)]
    I = [(x * .5, y * .62) for x, y in O]
    light = norm((-.4, .6, .7))
    def facet(P, base):
        n = face_normal(P)
        n = n if n[2] >= 0 else tuple(-v for v in n)
        k = .6 + .4 * max(0, dot(n, light)) + (.2 if n[2] > .99 else 0)
        c = tuple(min(1, v * k) for v in base)
        item_part(parts, [(P, [(0, 0)] * len(P))], None, c, lit=False)
    g = rgb(0x30d050)
    for zs in (1, -1):
        Iz = [(x, y, 1.5 * zs) for x, y in I]
        ring = [(x, y, 0) for x, y in O]
        table = Iz if zs > 0 else Iz[::-1]
        facet(table[:4], g); facet([table[0], table[3], table[4], table[5]], g)
        for i in range(6):
            j = (i + 1) % 6
            q = [ring[i], ring[j], Iz[j], Iz[i]]
            facet(q[::-1] if zs > 0 else q, g)
    return dict(parts=parts, r=5.6)

def make_pot():
    """a clay pot: round belly, narrow neck, flared lip, and a painted band of zigzag triangles"""
    parts = []
    clay, dark, paint = rgb(0xb07040), rgb(0x5a3420), rgb(0xe8c89a)
    prof = [(0, -4.5), (2.6, -4.5), (3.8, -3), (4.3, -.6), (4, 1.6), (2.9, 3), (2.2, 3.6), (2.3, 4.2), (2.9, 4.7), (0, 4.7)]
    solid(parts, lathep(prof, 10), Xf(), clay)
    solid(parts, outward(cylinder(4.33, 4.36, 1.1, 10)), Xf.of((0, -1.6, 0)), dark)       # dark band under the belly
    solid(parts, outward(cylinder(2.95, 2.95, .5, 10)), Xf.of((0, 4.5, 0)), dark)          # lip
    N = 7
    for i in range(N):                                                                    # painted triangles on the shoulder
        a = (i + .5) / N * 2 * math.pi
        for y0, y1, r0, r1, up in ((-1.05, 1.5, 4.38, 4.05, True),):
            w = 1.25
            ca, sa = math.cos(a), math.sin(a)
            base = [(sa * r0 - ca * w, y0, ca * r0 + sa * w), (sa * r0 + ca * w, y0, ca * r0 - sa * w)]
            tip = (sa * r1, y1, ca * r1)
            if up: tri = [base[0], base[1], tip]
            else:
                base = [(sa * r1 - ca * w, y1, ca * r1 + sa * w), (sa * r1 + ca * w, y1, ca * r1 - sa * w)]
                tri = [base[1], base[0], (sa * r0, y0, ca * r0)]
            item_part(parts, outward([([tuple(v * 1.02 if k != 1 else v for k, v in enumerate(q)) for q in tri], [(0, 0)] * 3)], (0, (y0 + y1) / 2, 0)), None, paint)
    return dict(parts=parts, r=4.6)

def make_heart():
    """a puffy red heart set in a raised pale-blue frame"""
    parts = []
    out = [(4.6 * math.sin(t) ** 3, 3.8 * math.cos(t) - 1.5 * math.cos(2 * t) - .6 * math.cos(3 * t) - .3 * math.cos(4 * t))
           for t in [i / 24 * 2 * math.pi for i in range(24)]]
    cy = -.4
    frame, frame_d, red, red_hi = rgb(0xa8e0dc), rgb(0x6aa8a8), rgb(0xe8402e), rgb(0xff7a5a)
    ring = lambda k: [(x * k, cy + (y - cy) * k) for x, y in out]
    outer, inner = ring(1), ring(.8)
    T = 1.1
    # frame: front rim (between outer and inner outlines), outer wall, back plate
    rim = [([(a[0], a[1], T), (b[0], b[1], T), (c[0], c[1], T + .2), (d[0], d[1], T + .2)][::-1], [(0, 0)] * 4)
           for a, b, c, d in [(outer[i], outer[(i + 1) % 24], inner[(i + 1) % 24], inner[i]) for i in range(24)]]
    item_part(parts, outward(rim, (0, cy, -5)), None, frame)
    wall = [([outer[i] + (T,), outer[i] + (-T,), outer[(i + 1) % 24] + (-T,), outer[(i + 1) % 24] + (T,)], [(0, 0)] * 4) for i in range(24)]
    item_part(parts, outward(wall, (0, cy, 0)), None, frame_d)
    back = [([(0, cy, -T), outer[(i + 1) % 24] + (-T,), outer[i] + (-T,)], [(0, 0)] * 3) for i in range(24)]
    item_part(parts, outward(back, (0, cy, 0)), None, frame_d)
    # the heart: domed from the inner outline up to a raised middle
    mid, top = ring(.45), (0, cy + .3, T + 1.6)
    dome = [([inner[i] + (T + .2,), inner[(i + 1) % 24] + (T + .2,), mid[(i + 1) % 24] + (T + 1.3,), mid[i] + (T + 1.3,)], [(0, 0)] * 4) for i in range(24)]
    item_part(parts, outward(dome, (0, cy, 0)), None, red)
    cap = [([mid[i] + (T + 1.3,), mid[(i + 1) % 24] + (T + 1.3,), top], [(0, 0)] * 3) for i in range(24)]
    item_part(parts, outward(cap, (0, cy, 0)), None, red_hi)
    return dict(parts=parts, r=4)

def make_bomb():
    parts = []
    solid(parts, outward(sphere(4, 8, 6)), Xf(), rgb(0x585c70))
    solid(parts, outward(cylinder(1.4, 1.6, 1.4, 6)), Xf.of((0, 4.2, 0)), rgb(0x80849a))
    solid(parts, boxp(.5, 2.6, .5), Xf.of((.5, 6, 0), (0, 0, -.35)), rgb(0xd8c8a0))
    solid(parts, [([(-.9, 0, 0), (0, .9, 0), (.9, 0, 0), (0, -.9, 0)], [(0, 0)] * 4)], Xf.of((1.1, 7.4, .3)), rgb(0xffd84a), lit=False, cull='none')
    return dict(parts=parts, r=4)

def make_wood_shield():
    parts = []
    out = [(-4.5, 4.5), (-4.6, 0), (-3.4, -3.6), (0, -6), (3.4, -3.6), (4.6, 0), (4.5, 4.5), (2.2, 5.2), (0, 5.4), (-2.2, 5.2)]
    for polys, col in extrude(out, (0, 0), .8, (rgb(0x9a6232), rgb(0x6a4020), rgb(0x4a2c16))):
        item_part(parts, polys, None, col)
    ring = [(2.6 * math.cos(t), .4 + 2.6 * math.sin(t)) for t in [i / 8 * 2 * math.pi for i in range(8)]]
    for polys, col in extrude(ring, (0, .4), 1.05, (rgb(0xc07a3a), rgb(0x6a4020), rgb(0x4a2c16))):
        item_part(parts, polys, None, col)
    return dict(parts=parts, r=2)

def make_chicken():
    parts = []
    white = rgb(0xf6f2ea)
    solid(parts, outward(sphere(3.2, 7, 5)), Xf.of(scale=(1.25, 1, 1)), white)
    solid(parts, outward(sphere(1.8, 6, 4)), Xf.of((3, 2.8, 0)), white)
    solid(parts, boxp(1.8, 1.4, .5), Xf.of((3, 4.8, 0)), rgb(0xe0302a))
    solid(parts, boxp(1.3, .8, .9), Xf.of((4.9, 2.7, 0)), rgb(0xf0b030))
    solid(parts, boxp(.7, 1.2, .5), Xf.of((3.9, 1.5, 0)), rgb(0xe0302a))
    solid(parts, boxp(2.6, 2.2, .8), Xf.of((-3.8, 1.6, 0), (0, 0, .5)), white)
    for z in (-1, 1): solid(parts, boxp(.5, 2.4, .5), Xf.of((.4, -3.6, z)), rgb(0xf0b030))
    return dict(parts=parts, r=4.6)

def make_coin():
    parts = []
    solid(parts, outward(cylinder(4, 4, 1.2, 10)), Xf.of(rot=(math.pi / 2, 0, 0)), rgb(0xe8b838))
    star = [((2.6 if i % 2 == 0 else 1.1) * math.sin(i * math.pi / 5), (2.6 if i % 2 == 0 else 1.1) * math.cos(i * math.pi / 5)) for i in range(10)]
    for polys, col in extrude(star, (0, 0), .75, (rgb(0xfff0a0), rgb(0xfff0a0), rgb(0xb08020))):
        item_part(parts, polys, None, col)
    return dict(parts=parts, r=4)

def make_stone():
    """a rounded standing stone, like a weathered bullet, with a carved ring on its face"""
    parts = []
    rnd_ = random.Random(11)
    prof = [(0, .86), (.25, .95), (1.1, 1), (1.9, .94), (2.4, .76), (2.75, .48), (2.95, .2)]
    N, S, rx, rz = 10, 3.6, 1.35, .95
    rings = []
    for y, k in prof:
        rings.append([(S * rx * k * math.sin(a) * rnd_.uniform(.94, 1.06), S * (y - 1.5), S * rz * k * math.cos(a) * rnd_.uniform(.94, 1.06))
                      for a in [i / N * 2 * math.pi for i in range(N)]])
    polys = []
    for r0, r1 in zip(rings, rings[1:]):
        for i in range(N):
            j = (i + 1) % N
            polys.append(([r0[i], r0[j], r1[j], r1[i]], [(0, 0)] * 4))
    tip, base = (0, S * 1.5, 0), (0, S * -1.5, 0)
    polys += [([rings[-1][i], rings[-1][(i + 1) % N], tip], [(0, 0)] * 3) for i in range(N)]
    polys += [([rings[0][(i + 1) % N], rings[0][i], base], [(0, 0)] * 3) for i in range(N)]
    item_part(parts, outward(polys, (0, 0, 0)), None, rgb(0x8e9098))
    # carved ring on the front face
    cz, cy, R0, R1 = S * rz * 1.0 + .05, S * (1.25 - 1.5), 1.5, 1
    groove = []
    for i in range(10):
        a0, a1 = i / 10 * 2 * math.pi, (i + 1) / 10 * 2 * math.pi
        groove.append(([(R0 * math.sin(a0), cy + R0 * math.cos(a0), cz), (R0 * math.sin(a1), cy + R0 * math.cos(a1), cz),
                        (R1 * math.sin(a1), cy + R1 * math.cos(a1), cz), (R1 * math.sin(a0), cy + R1 * math.cos(a0), cz)], [(0, 0)] * 4))
    item_part(parts, outward(groove, (0, cy, 0)), None, rgb(0x3a3c46), cull='none')
    for x in (-3.2, -1.6, 1.4, 3):   # grass at the foot
        item_part(parts, [([(x - .6, -5.4, 2.4), (x + .2, -3.4, 2.6), (x + .6, -5.4, 2.4)], [(0, 0)] * 3)], None, rgb(0x4b9a3c), cull='none')
    return dict(parts=parts, r=5.4)

ITEMS['log'] = make_log()
ITEMS['twigs'] = make_twigs()
ITEMS['paper'] = make_paper()
ITEMS['fairy'] = make_fairy_bottle()
ITEMS['fairy_blue'] = make_fairy_bottle(0x2f6ad8, 0x2a5cc0, 0x9cc4ff)       # the game tints the fairy inside to match
ITEMS['fairy_purple'] = make_fairy_bottle(0x8a3ad0, 0x7a30b8, 0xdab4ff)
ITEMS['bottle'] = make_fairy_bottle(0x8aa8b8, 0x7c98a8, 0xeaf6fa)     # empty: for catching a loose fairy
ITEMS['pear_spooky'] = make_pear('spooky')
ITEMS['pear_lying'] = make_pear('lying')
ITEMS['ocarina'] = make_ocarina()
for _n, _f in (('crate', make_crate), ('gem', make_crystal), ('chest', make_chest), ('pot', make_pot), ('heart', make_heart), ('bomb', make_bomb),
               ('wood_shield', make_wood_shield), ('coin', make_coin), ('stone', make_stone)):
    ITEMS[_n] = _f()
ITEM_ORDER = ['log', 'twigs', 'fairy', 'paper', 'pear_spooky', 'pear_lying', 'ocarina', 'crate',
              'gem', 'chest', 'pot', 'heart', 'bomb', 'wood_shield', 'coin', 'stone', 'fairy_blue', 'fairy_purple', 'bottle']
FUEL = {'log': (.4, 3), 'twigs': (.25, 2), 'fairy': (1, 1.4), 'fairy_blue': (1, 1.4), 'fairy_purple': (1, 1.4), 'bottle': (0, 1), 'paper': (.18, 1.1), 'pear_spooky': (.12, 2), 'pear_lying': (.12, 2),
        'ocarina': (.2, 2), 'deku_mask': (.3, 2.5), 'crate': (.45, 3),
        'gem': (.12, 1.2), 'chest': (.45, 3), 'pot': (.08, 1.2), 'heart': (.5, 1.5), 'bomb': (.35, .6), 'wood_shield': (.35, 2.6),
        'chicken': (.15, 1.5), 'coin': (.05, 1), 'stone': (.02, .8)}

# ------------------------------------------------------------------ props on the hearth, right of the arch (baked into the room)
def bake_item(d, xf):
    for part in d['parts']:
        for q, uv in part['polys']:
            P = [xf.p(v) for v in q]
            n = face_normal(P)
            k = .55 + .5 * max(0, dot(n, norm((-.5, .7, .6)))) if part['lit'] else 1
            add_static(P, None, None, tuple(min(1, c * k) for c in part['color']), 'decor', closed=part['cull'] != 'none')

def fairy_light(c, s=1):
    """a floating fairy: a soft blue glow, a white heart and two pairs of pale wings"""
    x, y, z = c
    for r, col, dz in ((3.2 * s, 0x3a8cff, 0), (1.9 * s, 0x9cd4ff, .2), (.9 * s, 0xffffff, .4)):
        add_static([(x, y + r, z + dz), (x - r, y, z + dz), (x, y - r, z + dz), (x + r, y, z + dz)], None, None, rgb(col), 'basic')
    for sx in (-1, 1):
        for wy, ww, wh in ((1.2, 4.2, 2.6), (-.8, 3, 1.8)):
            add_static([(x + sx * 1.2 * s, y + wy * .3 * s, z - .3), (x + sx * ww * s, y + (wy + wh * .5) * s, z - .3), (x + sx * (ww + .6) * s, y + (wy - wh * .3) * s, z - .3)][::sx],
                       None, None, rgb(0xd8ecff), 'basic')

bake_item(ITEMS['pot'], Xf.of((-80, HEARTH + 4.5 * 2.3, 10), (0, .4, 0), (2.3, 2.3, 2.3)))
bake_item(ITEMS['pot'], Xf.of((80, HEARTH + 4.5 * 2.3, 10), (0, -.3, 0), (2.3, 2.3, 2.3)))

# ------------------------------------------------------------------ particle and glow textures
def radial(size, stops):
    im = Image.new('RGBA', (size, size))
    c = (size - 1) / 2
    for y in range(size):
        for x in range(size):
            d = min(1, math.hypot(x - c, y - c) / (size / 2))
            for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
                if t0 <= d <= t1:
                    k = (d - t0) / max(1e-6, t1 - t0)
                    im.putpixel((x, y), tuple(int(c0[i] + (c1[i] - c0[i]) * k) for i in range(4))); break
    return im
TEX.add_a5i3('ember', radial(16, [(0, (255, 255, 255, 255)), (.3, (255, 255, 255, 255)), (.36, (255, 190, 90, 140)), (1, (255, 120, 30, 0))]))
TEX.add_a5i3('fairyglow', radial(32, [(0, (255, 255, 255, 255)), (.28, (255, 255, 255, 255)), (.34, (250, 250, 250, 230)), (.5, (230, 230, 230, 90)), (1, (210, 210, 210, 0))]))

def puff_rows():
    S = 32; im = Image.new('P', (S * 4, S * 4), 0); d = ImageDraw.Draw(im); k = S * 4 / 128
    lobes = [(64, 66, 40)] + [(64 + math.cos(i / 6 * 2 * math.pi + .4) * 34, 66 + math.sin(i / 6 * 2 * math.pi + .4) * 30, 15 + (i % 2) * 4) for i in range(6)]
    for a, b, r in lobes: d.ellipse([(a - r - 7) * k, (b - r - 7) * k, (a + r + 7) * k, (b + r + 7) * k], fill=1)
    for a, b, r in lobes: d.ellipse([(a - r) * k, (b - r) * k, (a + r) * k, (b + r) * k], fill=2)
    pts = []; t = 0.0
    while t < 10.5:
        rr = 3 + t * 3.2; pts.append(((60 + math.cos(t + 2.5) * rr) * k, (64 + math.sin(t + 2.5) * rr * .9) * k)); t += .15
    d.line(pts, fill=1, width=int(8 * k), joint='curve')
    im = im.resize((S, S), Image.NEAREST)
    return [[im.getpixel((x, y)) for x in range(S)] for y in range(S)]
_rows = puff_rows()
cream = rgb15(rgb(0xf6dfb6))
PUFF_PALS = {n: [0, cream, rgb15(rgb(c)), 0] for n, c in (('pink', 0xe7a0b0), ('purple', 0x8a58b0), ('orange', 0xf2a046))}
TEX.add_pal4('puff', _rows, PUFF_PALS['pink'])

# ------------------------------------------------------------------ bake static lighting
def light_factors(p, n):
    fill = max(0, dot(n, FILL_DIR))
    def point(pos, rng):
        L = sub(pos, p); d = length(L)
        att = max(0, 1 - d / rng)
        return att * max(0, dot(n, mul(L, 1 / max(d, 1e-6))))
    return fill, point(FIRE_POS, FIRE_RANGE), point(MANTEL_POS, MANTEL_RANGE)

def tex_s16(uv, t):
    T = TEX.list[t]; return (uv[0] * T['w'] * 16, (1 - uv[1]) * T['h'] * 16)

BATCHES = []     # (tex, prim, mode, alpha, verts)
def build_static():
    groups = {}
    for poly in STATIC:
        n = len(poly['pts'])
        if n > 4:
            continue
        key = (poly['tex'] if poly['tex'] is not None else -1, n, poly['mode'], poly['alpha'])
        groups.setdefault(key, []).append(poly)
    for key in sorted(groups, key=lambda k: (k[3] < 31, k[2] == 'basic', k[0], k[1])):
        tex, n, mode, alpha = key
        verts = []
        for poly in groups[key]:
            sts = [tex_s16(uv, tex) for uv in poly['uvs']] if tex >= 0 else [(0, 0)] * n
            if tex >= 0 and TEX.list[tex]['repeat']:
                # keep texture coordinates inside the DS's +-2048 texel range
                T = TEX.list[tex]
                ss = min(s for s, _ in sts) // (T['w'] * 16) * T['w'] * 16
                tt = min(t for _, t in sts) // (T['h'] * 16) * T['h'] * 16
                sts = [(s - ss, t - tt) for s, t in sts]
            for p, nn, st in zip(poly['pts'], poly['nrms'], sts):
                f = light_factors(p, nn)
                verts.append(dict(p=p, st=st, col=poly['color'], f=f))
        BATCHES.append(dict(tex=tex, prim=n, mode=mode, alpha=alpha, verts=verts))
build_static()

# ------------------------------------------------------------------ software preview (also renders the tray icons)
def raster(tris, W, H, project, bg=(13, 11, 42), supersample=1):
    """tris: (pts3d, uvs, texindex or -1, colours per vertex (0..1+), alpha 0..1). project(p) -> (sx, sy, depth)"""
    W2, H2 = W * supersample, H * supersample
    img = np.zeros((H2, W2, 4), np.float32); img[..., :3] = np.array(bg) / 255; img[..., 3] = 0 if bg is None else 1
    zb = np.full((H2, W2), np.inf, np.float32)
    texarr = {}
    order = sorted(range(len(tris)), key=lambda i: tris[i][4] < 1)
    for i in order:
        pts, uvs, tex, cols, alpha = tris[i]
        sp = [project(p) for p in pts]
        if any(s is None for s in sp): continue
        sp = [(x * supersample, y * supersample, z) for x, y, z in sp]
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = sp
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(area) < 1e-9: continue
        minx, maxx = max(0, int(min(x0, x1, x2))), min(W2 - 1, int(max(x0, x1, x2)) + 1)
        miny, maxy = max(0, int(min(y0, y1, y2))), min(H2 - 1, int(max(y0, y1, y2)) + 1)
        if minx > maxx or miny > maxy: continue
        xs, ys = np.meshgrid(np.arange(minx, maxx + 1) + .5, np.arange(miny, maxy + 1) + .5)
        w0 = ((x1 - xs) * (y2 - ys) - (x2 - xs) * (y1 - ys)) / area
        w1 = ((x2 - xs) * (y0 - ys) - (x0 - xs) * (y2 - ys)) / area
        w2 = 1 - w0 - w1
        m = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not m.any(): continue
        iz = w0 / z0 + w1 / z1 + w2 / z2
        z = 1 / iz
        sub_zb = zb[miny:maxy + 1, minx:maxx + 1]
        m &= z < sub_zb
        col = sum(np.array(cols[k])[None, None, :] * (w / sp[k][2] * z)[..., None] for k, w in enumerate((w0, w1, w2)))
        a = np.full(z.shape, alpha, np.float32)
        if tex >= 0:
            if tex not in texarr:
                T = TEX.list[tex]
                texarr[tex] = np.array(T['img'].convert('RGBA'), np.float32) / 255 if T['img'] is not None else np.ones((T['h'], T['w'], 4), np.float32)
            ta = texarr[tex]; th, tw = ta.shape[:2]
            u = sum(uvs[k][0] * (w / sp[k][2] * z) for k, w in enumerate((w0, w1, w2)))
            v = sum(uvs[k][1] * (w / sp[k][2] * z) for k, w in enumerate((w0, w1, w2)))
            ui = (np.floor(u * tw).astype(int)) % tw; vi = (np.floor((1 - v) * th).astype(int)) % th
            s = ta[vi, ui]
            col = col * s[..., :3]; a = a * s[..., 3]
            m &= s[..., 3] > .5
        col = np.clip(col, 0, 1)
        region = img[miny:maxy + 1, minx:maxx + 1]
        if alpha >= 1:
            region[m, :3] = col[m]; region[m, 3] = 1; sub_zb[m] = z[m]
        else:
            region[m, :3] = region[m, :3] * (1 - a[m, None]) + col[m] * a[m, None]; region[m, 3] = np.maximum(region[m, 3], a[m])
    if supersample > 1:
        img = img.reshape(H, supersample, W, supersample, 4).mean(axis=(1, 3))
    return Image.fromarray((img * 255).astype(np.uint8), 'RGBA')

SHOWN = .55
def static_colour(v, mode, shown=SHOWN):
    amb = mul(rgb(0x7070b8), .22 + .3 * shown)
    fill = mul(rgb(0x8090ff), .25 * v['f'][0])
    import colorsys
    fc = colorsys.hls_to_rgb(.07 + shown * .03, .55, 1)
    fire = mul(fc, (.15 + 2.6 * shown) * v['f'][1])
    mant = mul(rgb(0xffb070), (.35 + .9 * shown) * v['f'][2])
    L = add(add(amb, fill), add(fire, mant))
    if mode == 'glow': L = add(L, mul((1, .3, .05), 1.2 * max(.12, shown * .55)))
    if mode == 'basic': L = (1, 1, 1)
    if mode == 'decor': k = .1 + .9 * min(1, shown * 1.6); L = (k, k, k)
    return tuple(min(1, v['col'][i] * L[i]) for i in range(3))

def cam_project(W, H):
    f = 1 / T20
    def pr(p):
        x, y, z = to_view(p)
        if z < 1: return None
        return (W / 2 + x / z * f * H / 2, H / 2 - y / z * f * H / 2, z)
    return pr

# ------------------------------------------------------------------ tray icons and bottom-screen picture
def item_tris(t, xf, light=norm((-.4, .6, .8))):
    tris = []
    for part in ITEMS[t]['parts']:
        for q, uv in part['polys']:
            P = [xf.p(p) for p in q]
            n = face_normal(P)
            k = .45 + .75 * max(0, dot(n, light)) if part['lit'] else 1
            col = tuple(min(1, c * k + e) for c, e in zip(part['color'], part['emis']))
            tex = part['tex'] if part['tex'] is not None else -1
            a = part['alpha'] / 31
            for i in range(1, len(P) - 1):
                tris.append(([P[0], P[i], P[i + 1]], [uv[0], uv[i], uv[i + 1]], tex, [col] * 3, a))
    return tris

ICON = 42
def render_icon(t):
    view = {'log': (.45, -.35), 'twigs': (.6, .3), 'fairy': (.15, -.2), 'fairy_blue': (.15, -.2), 'fairy_purple': (.15, -.2), 'bottle': (.15, -.2), 'paper': (.3, .4), 'pear_spooky': (.2, .5), 'pear_lying': (.35, .3), 'ocarina': (.35, -.25),
            'deku_mask': (.15, .35), 'book': (.7, .5), 'crate': (.45, .6), 'heart': (.1, 0), 'coin': (.1, .25), 'wood_shield': (.1, .3), 'chicken': (.15, -.5), 'stone': (.1, .3), 'chest': (.42, .3), 'gem': (.15, .4), 'candle': (.25, .3), 'sock': (.15, .4), 'marshmallow': (.35, -.5)}.get(t, (.4, .45))
    xf = Xf.of(rot=(view[0], view[1], 0), order='YXZ') if False else Xf(mm(rx(view[0]), ry(view[1])))
    tris = item_tris(t, xf)
    allp = [p for tr in tris for p in tr[0]]
    lo, hi = bbox(allp); c = mul(add(lo, hi), .5)
    s = (ICON - 6) / max(hi[0] - lo[0], hi[1] - lo[1])
    pr = lambda p: (ICON / 2 + (p[0] - c[0]) * s, ICON / 2 - (p[1] - c[1]) * s, 100 - p[2])
    im = raster(tris, ICON, ICON, pr, bg=(0, 0, 0), supersample=1)
    # transparent background: pixels nothing was drawn on
    covered = raster([(tr[0], tr[1], -1, [(1, 1, 1)] * 3, 1) for tr in tris], ICON, ICON, pr, bg=(0, 0, 0))
    a = np.array(covered)[..., 0] > 128
    arr = np.array(im); arr[..., 3] = np.where(a, 255, 0)
    if t.startswith('fairy'):   # the fairy inside: a pink, blue or purple glow
        yy, xx = np.mgrid[0:ICON, 0:ICON]; d = np.hypot(xx - ICON / 2 + 1, yy - ICON / 2 - 1)
        g = np.clip(1 - d / 9, 0, 1)[..., None]
        arr[..., :3] = np.clip(arr[..., :3] * (1 - g) + np.array({'fairy': [255, 150, 240], 'fairy_blue': [110, 190, 255], 'fairy_purple': [200, 110, 255]}[t]) * g, 0, 255)
        arr[d < 2.5, :3] = 255
    return Image.fromarray(arr.astype(np.uint8), 'RGBA')

def outline(im, col=(20, 14, 40)):
    arr = np.array(im); a = arr[..., 3] > 0
    grow = a.copy()
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)): grow |= np.roll(np.roll(a, dy, 0), dx, 1)
    ring = grow & ~a
    arr[ring, :3] = col; arr[ring, 3] = 255
    return Image.fromarray(arr, 'RGBA')

def icon_to_obj(im):
    """64x64 4bpp sprite tiles (1D mapping) + 16-colour palette; index 0 transparent"""
    canvas = Image.new('RGBA', (64, 64)); canvas.paste(im, ((64 - im.width) // 2, (64 - im.height) // 2))
    rgbim = canvas.convert('RGB'); mask = [a > 0 for *_, a in canvas.getdata()]
    q = rgbim.quantize(15, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    qp = (q.getpalette() + [0] * 48)[:45]
    pal = [0] + [rgb15((qp[i * 3] / 255, qp[i * 3 + 1] / 255, qp[i * 3 + 2] / 255)) for i in range(15)]
    idx = [(i + 1) if m else 0 for i, m in zip(q.getdata(), mask)]
    tiles = []
    for ty in range(8):
        for tx in range(8):
            for y in range(8):
                row = idx[(ty * 8 + y) * 64 + tx * 8:(ty * 8 + y) * 64 + tx * 8 + 8]
                for x in range(0, 8, 2): tiles.append(row[x] | row[x + 1] << 4)
    return bytes(tiles), pal

ICONS = {t: outline(render_icon(t)) for t in ITEM_ORDER}

# tray layout on the bottom screen (centres); shared with the C code through scene_data.h
# kind: slot (also rests on the hearth, at that slot), hidden (only in the tray; flies in from below), pear (lives in the room)
COLS = [21, 64, 107, 149, 192, 235]
ROWS = [52, 106, 159]
LAST = [(a + b) // 2 for a, b in zip(COLS, COLS[1:])]   # the bottom row has five, centred
TRAY = [('gem', COLS[0], ROWS[0], 'hidden', 0), ('chest', COLS[1], ROWS[0], 'hidden', 0), ('pot', COLS[2], ROWS[0], 'hidden', 0),
        ('fairy', COLS[3], ROWS[0] - 2, 'hidden', 0), ('ocarina', COLS[4], ROWS[0], 'hidden', 0), ('heart', COLS[5], ROWS[0], 'hidden', 0),
        ('twigs', COLS[0], ROWS[1], 'slot', 1), ('bomb', COLS[1], ROWS[1], 'hidden', 0), ('wood_shield', COLS[2], ROWS[1], 'hidden', 0),
        ('crate', COLS[3], ROWS[1], 'hidden', 0), ('coin', COLS[4], ROWS[1], 'hidden', 0), ('stone', COLS[5], ROWS[1], 'hidden', 0),
        ('log', COLS[0], ROWS[2], 'slot', 0), ('pear_spooky', COLS[1], ROWS[2], 'hidden', 0), ('paper', COLS[2], ROWS[2], 'slot', 3),
        ('pear_lying', COLS[3], ROWS[2], 'hidden', 0), ('fairy_blue', COLS[4], ROWS[2] - 2, 'hidden', 0), ('fairy_purple', COLS[5], ROWS[2] - 2, 'hidden', 0),
        ('bottle', COLS[4], ROWS[2] - 2, 'hidden', 0)]   # shares the blue fairy's spot: only out while a tiny fairy is loose
assert len({t for t, *_ in TRAY}) == len(TRAY), 'every spot in the tray holds something different'
BAR = (42, 9, 242, 12)   # heat bar box x0,y0,x1,y1: a thin line along the top
BTN = (6, 1, 32, 20)     # pause button, left of the bar

def font(sz):
    for f in ('/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf', '/System/Library/Fonts/Supplemental/Arial Bold.ttf'):
        try: return ImageFont.truetype(f, sz)
        except OSError: pass
    return ImageFont.load_default()

def bottom_picture():
    W, H = 256, 192
    im = Image.new('RGB', (W, H), (13, 11, 42)); d = ImageDraw.Draw(im)
    for y in range(H):   # night indigo, warming toward the hearth
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(13 + 22 * k), int(11 + 8 * k), int(42 - 4 * k)))
    # the hearth ledge the things rest on: the model's hearth texture, darkened, behind all three rows
    hearth = BBTEX[next(i for i, t in BBTEX.items() if t['name'] == 'hearth')]['img'].convert('RGB')
    top = 22
    ledge = Image.new('RGB', (W, H - top))
    for x in range(0, W, 64):
        for y in range(0, H - top, 64): ledge.paste(hearth, (x, y))
    ledge = Image.eval(ledge, lambda v: int(v * .42))
    im.paste(ledge, (0, top))
    d.line([(0, top), (W, top)], fill=(255, 179, 71), width=1)
    d.line([(0, top + 1), (W, top + 1)], fill=(90, 50, 30), width=2)
    for (t, x, y, *_ ) in TRAY:   # soft dark spots under each thing
        d.ellipse([x - 17, y + 13, x + 17, y + 20], fill=tuple(int(c * .75) for c in im.getpixel((x, y + 18))))
    x0, y0, x1, y1 = BAR
    d.rounded_rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], radius=3, fill=(30, 18, 40), outline=(255, 241, 214))
    d.rounded_rectangle(list(BTN), radius=5, fill=(30, 18, 40), outline=(255, 241, 214))   # its icon is drawn by the game
    return im

BG = bottom_picture()

# ------------------------------------------------------------------ preview
if PREVIEW:
    tris = []
    for b in BATCHES:
        vs = b['verts']; n = b['prim']
        for i in range(0, len(vs), n):
            q = vs[i:i + n]
            cols = [static_colour(v, b['mode']) for v in q]
            for k in range(1, n - 1):
                idx = [0, k, k + 1]
                uvs = [(q[j]['st'][0] / 16 / TEX.list[b['tex']]['w'], 1 - q[j]['st'][1] / 16 / TEX.list[b['tex']]['h']) if b['tex'] >= 0 else (0, 0) for j in idx]
                tris.append(([q[j]['p'] for j in idx], uvs, b['tex'], [cols[j] for j in idx], b['alpha'] / 31))
    for t in ('pear_spooky', 'pear_lying', 'ocarina'):
        home = ITEMS[t]['home']
        R = euler(0, math.radians(-14), .08) if t == 'ocarina' else I3
        for tr in item_tris(t, Xf(R, home)): tris.append(tr)
    for i, (t, x) in enumerate([('log', -34), ('twigs', -17), ('fairy', 0), ('paper', 17), ('log', 34)]):
        r = ITEMS[t]['r']
        for tr in item_tris(t, Xf(I3, (x, HEARTH + r, 17))): tris.append(tr)
    im = raster(tris, 256, 192, cam_project(256, 192))
    im.convert('RGB').resize((768, 576), Image.NEAREST).save(OUT.parent / 'preview_top.png')
    BG.resize((768, 576), Image.NEAREST).save(OUT.parent / 'preview_bottom_bg.png')
    sheet = Image.new('RGBA', (ICON * len(ITEM_ORDER), ICON), (40, 30, 60, 255))
    for i, t in enumerate(ITEM_ORDER): sheet.alpha_composite(ICONS[t], (i * ICON, 0))
    sheet.resize((ICON * 3 * len(ITEM_ORDER), ICON * 3), Image.NEAREST).save(OUT.parent / 'preview_icons.png')

# ------------------------------------------------------------------ write C
OUT.mkdir(parents=True, exist_ok=True)
def carr(ctype, name, vals, per=16):
    s = 'const %s %s[%d] __attribute__((aligned(4))) = {\n' % (ctype, name, len(vals))
    for i in range(0, len(vals), per): s += '  ' + ','.join(str(v) for v in vals[i:i + per]) + ',\n'
    return s + '};\n'
def s16(v): return max(-32768, min(32767, int(round(v))))
def u8(v): return max(0, min(255, int(round(v * 255))))
def v10(n): return (int(round(n[0] * 511)) & 0x3ff) | (int(round(n[1] * 511)) & 0x3ff) << 10 | (int(round(n[2] * 511)) & 0x3ff) << 20

c = ['/* generated by tools/convert.py: do not edit */', '#include "scene_data.h"', '']
h = ['/* generated by tools/convert.py: do not edit */', '#pragma once', '#include <nds/ndstypes.h>', '',
     'typedef struct { u16 w, h; u8 fmt, repeat, transp, pad; const u8 *data; u32 size; const u16 *pal; u16 npal; } TexDef;',
     'typedef struct { s16 x, y, z, s, t; u8 r, g, b, fill, fire, mantel; } SVert;',
     'typedef struct { s16 tex; u8 prim, mode, alpha, pad; u16 first, count; } SBatch;',
     'typedef struct { s16 x, y, z, s, t, pad; u32 n; } IVert;',
     'typedef struct { s16 tex; u8 lit, cull, alpha, pad; u16 color, emis; u16 first3, count3, first4, count4; } IPart;',
     'typedef struct { u8 first, nparts; s16 r16; s16 hx, hy, hz; } IType;   /* r16, home: units x16 */',
     'enum { MODE_LIT, MODE_GLOW, MODE_BASIC, MODE_DECOR };', 'enum { CULL_BACK, CULL_FRONT, CULL_NONE };', '']
# textures
for i, T in enumerate(TEX.list):
    c.append(carr('u8', 'tex%d_data' % i, list(T['data']), 32))
    if T['pal']: c.append(carr('u16', 'tex%d_pal' % i, T['pal'], 16))
c.append('const TexDef textures[%d] = {' % len(TEX.list))
for i, T in enumerate(TEX.list):
    c.append('  {%d,%d,%d,%d,%d,0,tex%d_data,%d,%s,%d}, /* %s */' % (T['w'], T['h'], T['fmt'], int(T['repeat']), int(T['transp']), i, len(T['data']),
                                                             ('tex%d_pal' % i) if T['pal'] else '0', len(T['pal']), T['name']))
c.append('};')
h.append('#define NUM_TEXTURES %d' % len(TEX.list))
h.append('extern const TexDef textures[NUM_TEXTURES];')
for name in ('ember', 'fairyglow', 'puff'): h.append('#define TEX_%s %d' % (name.upper(), TEX.ids[name]))
h.append('extern const u16 puff_pals[3][4];')
c.append(carr('u16', 'puff_pals', PUFF_PALS['pink'] + PUFF_PALS['purple'] + PUFF_PALS['orange']).replace('puff_pals[12]', 'puff_pals[3][4]'))

# static scene
sv, sb = [], []
MODES = {'lit': 0, 'glow': 1, 'basic': 2, 'decor': 3}
for b in BATCHES:
    first = len(sv)
    for v in b['verts']:
        p, st, col, f = v['p'], v['st'], v['col'], v['f']
        sv.append('{%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d}' % (s16(p[0] * 64), s16(p[1] * 64), s16(p[2] * 64), s16(st[0]), s16(st[1]),
                                                     u8(col[0]), u8(col[1]), u8(col[2]), u8(f[0]), u8(f[1]), u8(f[2])))
    sb.append('{%d,%d,%d,%d,0,%d,%d}' % (b['tex'], b['prim'], MODES[b['mode']], b['alpha'], first, len(sv) - first))
c.append('const SVert static_verts[%d] = {\n  %s\n};' % (len(sv), ',\n  '.join(sv)))
c.append('const SBatch static_batches[%d] = {\n  %s\n};' % (len(sb), ',\n  '.join(sb)))
h += ['#define NUM_SVERTS %d' % len(sv), '#define NUM_SBATCHES %d' % len(sb),
      'extern const SVert static_verts[NUM_SVERTS];', 'extern const SBatch static_batches[NUM_SBATCHES];']

# items
iv, ip, it = [], [], []
CULL = {'back': 0, 'front': 1, 'none': 2}
for tname in ITEM_ORDER:
    d = ITEMS[tname]; first = len(ip)
    for part in d['parts']:
        ranges = []
        for prim in (3, 4):
            f0 = len(iv)
            for q, uv in part['polys']:
                if len(q) != prim: continue
                n = face_normal(q)
                for p, u in zip(q, uv):
                    st = tex_s16(u, part['tex']) if part['tex'] is not None else (0, 0)
                    iv.append('{%d,%d,%d,%d,%d,0,%du}' % (s16(p[0] * 256), s16(p[1] * 256), s16(p[2] * 256), s16(st[0]), s16(st[1]), v10(mul(n, .998))))
            ranges += [f0, len(iv) - f0]
        ip.append('{%d,%d,%d,%d,0,%d,%d,%d,%d,%d,%d}' % (part['tex'] if part['tex'] is not None else -1, int(part['lit']), CULL[part['cull']], part['alpha'],
                                                        rgb15(part['color']), rgb15(part['emis']), *ranges))
    home = d.get('home') or (0, 0, 0)
    it.append('{%d,%d,%d,%d,%d,%d} /* %s */' % (first, len(ip) - first, s16(d['r'] * 16), s16(home[0] * 16), s16(home[1] * 16), s16(home[2] * 16), tname))
c.append('const IVert item_verts[%d] = {\n  %s\n};' % (len(iv), ',\n  '.join(iv)))
c.append('const IPart item_parts[%d] = {\n  %s\n};' % (len(ip), ',\n  '.join(ip)))
c.append('const IType item_types[%d] = {\n  %s\n};' % (len(it), ',\n  '.join(it)))
c.append('const float item_fuel[] = { %s };' % ', '.join('%.3ff' % FUEL[t][0] for t in ITEM_ORDER))
c.append('const float item_burn[] = { %s };' % ', '.join('%.3ff' % FUEL[t][1] for t in ITEM_ORDER))
h += ['enum { %s, NUM_ITEM_TYPES };' % ', '.join('IT_' + t.upper() for t in ITEM_ORDER),
      'extern const float item_fuel[NUM_ITEM_TYPES], item_burn[NUM_ITEM_TYPES];', 'extern const IVert item_verts[%d];' % len(iv), '#define NUM_ITEM_PARTS %d' % len(ip), 'extern const IPart item_parts[NUM_ITEM_PARTS];', 'extern const IType item_types[NUM_ITEM_TYPES];']

# icons + tray + bottom picture
# all icons share one 256-colour sprite palette (index 0 transparent): 64x64, 8bpp, 1D tiles
canv = []
for t in ITEM_ORDER:
    cv = Image.new('RGBA', (64, 64)); im = ICONS[t]; cv.paste(im, ((64 - im.width) // 2, (64 - im.height) // 2)); canv.append(cv)
strip = Image.new('RGB', (64 * len(canv), 64))
for i, cv in enumerate(canv): strip.paste(cv.convert('RGB'), (i * 64, 0))
q = strip.quantize(255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
qp = (q.getpalette() + [0] * 768)[:765]
pal = [0] + [rgb15((qp[i * 3] / 255, qp[i * 3 + 1] / 255, qp[i * 3 + 2] / 255)) for i in range(255)]
tiles = []
for i, cv in enumerate(canv):
    alpha = np.array(cv)[..., 3] > 0
    idx = np.array(q.crop((i * 64, 0, i * 64 + 64, 64))).astype(int) + 1
    idx[~alpha] = 0
    for ty in range(8):
        for tx in range(8):
            tiles += idx[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].flatten().tolist()
c.append(carr('u8', 'icon_tiles', tiles, 32))
c.append(carr('u16', 'icon_pal', pal, 16))
h += ['extern const u8 icon_tiles[%d];   /* 4096 bytes per item type */' % len(tiles), 'extern const u16 icon_pal[256];']
h.append('typedef struct { u8 type, x, y, kind, slot; } TraySlot;\nenum { TRAY_SLOT, TRAY_HIDDEN, TRAY_PEAR };')
h.append('#define NUM_TRAY %d\n#define TRAY_COLS %d' % (len(TRAY), len(COLS)))
h.append('extern const TraySlot tray[NUM_TRAY];')
c.append('const TraySlot tray[NUM_TRAY] = { %s };' % ', '.join('{IT_%s,%d,%d,TRAY_%s,%d}' % (t.upper(), x, y, k.upper(), s) for t, x, y, k, s in TRAY))
h.append('#define CAM_X %ff\n#define CAM_Y %ff\n#define CAM_Z %ff\n#define LOOK_X %ff\n#define LOOK_Y %ff\n#define LOOK_Z %ff' % (CAM + LOOK))
h.append('#define BAR_X0 %d\n#define BAR_Y0 %d\n#define BAR_X1 %d\n#define BAR_Y1 %d' % BAR)
h.append('#define BTN_X0 %d\n#define BTN_Y0 %d\n#define BTN_X1 %d\n#define BTN_Y1 %d' % BTN)
bgpx = [0x8000 | rgb15((r / 255, g / 255, b / 255)) for r, g, b in BG.getdata()]
c.append(carr('u16', 'bottom_bg', bgpx, 32))
h.append('extern const u16 bottom_bg[256*192];')

(OUT / 'scene_data.c').write_text('\n'.join(c) + '\n')
# ---- the fire's sound: tools/src_assets/fire_loop.mp3 as 8-bit mono PCM, its end crossfaded into its start so it loops cleanly
import subprocess
FIRE_SR = 16384
raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(SRC / 'fire_loop.mp3'), '-ac', '1', '-ar', str(FIRE_SR), '-f', 'f32le', '-'],
                     check=True, capture_output=True).stdout
pcm = np.frombuffer(raw, np.float32).copy()
X = FIRE_SR // 2                                   # half a second of crossfade
fade = np.linspace(0, 1, X, dtype=np.float32)
loop = pcm[X:].copy()
loop[-X:] = pcm[-X:] * (1 - fade) + pcm[:X] * fade
loop /= max(1e-6, np.abs(loop).max())
loop = (np.clip(loop * 127, -127, 127)).astype(np.int8)
loop = loop[:len(loop) // 4 * 4]
c.append('const s8 fire_loop[%d] __attribute__((aligned(4))) = {' % len(loop))
for i in range(0, len(loop), 40): c.append(','.join(str(int(v)) for v in loop[i:i + 40]) + ',')
c.append('};')
h += ['#define FIRE_SR %d' % FIRE_SR, 'extern const s8 fire_loop[%d];' % len(loop)]
(OUT / 'scene_data.c').write_text('\n'.join(c) + '\n')
(OUT / 'scene_data.h').write_text('\n'.join(h) + '\n')

npoly = sum(len(b['verts']) // b['prim'] for b in BATCHES)
print('static: %d polys (%d verts) in %d batches; items: %d verts; textures: %d (%d KB data)' % (
    npoly, len(sv), len(sb), len(iv), len(TEX.list), sum(len(T['data']) for T in TEX.list) // 1024))
