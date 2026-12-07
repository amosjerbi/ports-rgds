"""Minimal binary FBX reader: enough to pull the mesh and model transforms out of HylianShield.fbx."""
import struct, zlib

class Node:
    def __init__(s, name, props, kids): s.name, s.props, s.kids = name, props, kids
    def find(s, name): return next((k for k in s.kids if k.name == name), None)
    def all(s, name): return [k for k in s.kids if k.name == name]
    def __repr__(s): return 'Node(%s, %d props, %d kids)' % (s.name, len(s.props), len(s.kids))

def _prop(b, o):
    t = chr(b[o]); o += 1
    fixed = {'Y': ('<h', 2), 'C': ('<?', 1), 'I': ('<i', 4), 'F': ('<f', 4), 'D': ('<d', 8), 'L': ('<q', 8)}
    if t in fixed:
        f, n = fixed[t]; return struct.unpack_from(f, b, o)[0], o + n
    if t in 'fdlib':
        ln, enc, cl = struct.unpack_from('<III', b, o); o += 12
        raw = b[o:o + cl]; o += cl
        if enc: raw = zlib.decompress(raw)
        f = {'f': 'f', 'd': 'd', 'l': 'q', 'i': 'i', 'b': '?'}[t]
        return list(struct.unpack('<%d%s' % (ln, f), raw)), o
    if t in 'SR':
        ln, = struct.unpack_from('<I', b, o); o += 4
        v = b[o:o + ln]; o += ln
        return (v.decode('utf8', 'replace') if t == 'S' else v), o
    raise ValueError('prop type %r' % t)

def _node(b, o, v):
    if v >= 7500: end, np, pl = struct.unpack_from('<QQQ', b, o); o += 24
    else: end, np, pl = struct.unpack_from('<III', b, o); o += 12
    nl = b[o]; o += 1
    if end == 0: return None, o
    name = b[o:o + nl].decode(); o += nl
    props = []
    for _ in range(np):
        p, o = _prop(b, o); props.append(p)
    kids = []
    while o < end:
        k, o = _node(b, o, v)
        if k is None: break
        kids.append(k)
    return Node(name, props, kids), end

def load(path):
    b = open(path, 'rb').read()
    assert b[:20] == b'Kaydara FBX Binary  ', 'not a binary FBX'
    v, = struct.unpack_from('<I', b, 23); o = 27
    top = []
    while o < len(b) - 160:
        n, o = _node(b, o, v)
        if n is None: break
        top.append(n)
    return Node('root', [], top)

def p70(node):
    out = {}
    pr = node.find('Properties70')
    if pr:
        for p in pr.all('P'): out[p.props[0]] = p.props[4:]
    return out
