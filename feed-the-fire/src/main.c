/* Feed the Fire, for Nintendo DS.
 *
 * Top screen: the hearth in 3D, built from the web page's Blockbench model and decor
 * (tools/convert.py). The camera never moves, so the room is lit offline: every vertex
 * carries how much fill, fire and mantel light it gets, and each frame mixes those with
 * the fire's live strength and colour. The throwables use the DS's own lights.
 * The cartoon flame is the page's shader, run on the CPU into a 32x32 texture.
 *
 * Bottom screen: the toss tray. Tap a thing to toss it in, or drag it and flick upward
 * to throw it where you aim. D-pad + A works too; SELECT turns the sound off and on.
 */
#include <nds.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "scene_data.h"

#define HOLD 5.0f     /* seconds the fire holds after a feed */
#define DECAY 0.025f  /* then it drains this much a second: about 40 s from full to out */
#define FEED 0.55f    /* each thing gives this share of its fuel: building to full takes a few */
#define BOOST_BLUE 20.0f    /* seconds a blue fairy's bar lasts with nothing fed */
#define BOOST_PURPLE 25.0f  /* a purple fairy's (purple burns brighter still) */
#define BOOST_START 0.7f    /* a fairy's bar starts here; feeding fills it, reaching max unlocks the next fairy */
#define BOOST_END 0.25f     /* drained to here, the boost is over and the bar is red again */
#define UNLOCK 0.995f       /* the bar counts as maxed */
#define LOOSE_TIME 12.0f    /* seconds an escaped fairy floats around before it is gone for good */
#define NSTEP 7       /* flame palettes between one colour and the next: orange -> blue -> purple */
#define NPAL (2 * NSTEP + 1)
#define G (-260.0f)
#define HEARTH 10.0f
#define FUEL item_fuel   /* per thing: tools/convert.py */
#define BURN item_burn
static const float OPENING[7][2] = { { -42, 10 }, { -34, 58 }, { -18, 75 }, { 0, 79 }, { 18, 75 }, { 34, 58 }, { 42, 10 } };
static const float SLOT_X[5] = { -34, -17, 0, 17, 34 };

static inline float clampf(float v, float a, float b) { return v < a ? a : v > b ? b : v; }
static inline float frand(void) { return (rand() & 0xffff) / 65536.0f; }
static inline float fminf_(float a, float b) { return a < b ? a : b; }
static inline float fmaxf_(float a, float b) { return a > b ? a : b; }

/* ------------------------------------------------------------------ fire state */
static float heat = .3f, shown = .3f, last_feed = 0, now_s = 0;
/* the blue and purple fairies turn the fire blue or purple for a while, full and brighter,
   before it settles back to its usual orange-red */
static float bar_shown = .3f;   /* the gauge as drawn; shown: the fire's strength 0..1 */
static int boost_kind;          /* 0 none, 1 blue, 2 purple */

static float tint_t;            /* 0 orange, 1 blue, 2 purple: eased */
static float blue_t;            /* tint_t / 2: how far past orange, for brightness */
static inline int is_fairy(int t) { return t == IT_FAIRY || t == IT_FAIRY_BLUE || t == IT_FAIRY_PURPLE; }
static inline int earned(int t) { return t == IT_FAIRY_BLUE || t == IT_FAIRY_PURPLE || t == IT_BOTTLE; }
static inline float tint3(float a, float b, float c) { return tint_t < 1 ? a + (b - a) * tint_t : b + (c - b) * (tint_t - 1); }
static volatile int vblanks;

/* ------------------------------------------------------------------ textures (manual VRAM layout) */
static u32 tex_param[NUM_TEXTURES], tex_pal[NUM_TEXTURES];
static u32 fire_param, fire_pal, fire_pal0;
static u32 puff_pal_base[3];
#define TEXVRAM ((vu16 *)VRAM_A)      /* bank A: texture slot 0 */
#define PALVRAM ((vu16 *)VRAM_E)      /* bank E: texture palettes */
static int size_code(int n) { int c = 0; while ((8 << c) < n) c++; return c; }
static void copy16(vu16 *dst, const void *src, u32 bytes)
{
    const u16 *s = src;
    for (u32 i = 0; i < bytes / 2; i++) dst[i] = s[i];
}

static u8 fire_px[32 * 32] __attribute__((aligned(4)));
static volatile int fire_dirty;
static const u16 fire_palette[32] = {
    RGB15(31, 29, 19), RGB15(31, 23, 7), RGB15(31, 28, 17), RGB15(31, 13, 2),
};

static void upload_textures(void)
{
    vramSetBankA(VRAM_A_LCD);
    vramSetBankB(VRAM_B_LCD);
    vramSetBankE(VRAM_E_LCD);
    u32 toff = 0, poff = 0;
    for (int i = 0; i < NUM_TEXTURES; i++) {
        const TexDef *t = &textures[i];
        toff = (toff + 7) & ~7u;
        copy16(TEXVRAM + toff / 2, t->data, t->size);
        tex_param[i] = (toff >> 3) | (t->repeat ? (3 << 16) : 0) | (size_code(t->w) << 20) | (size_code(t->h) << 23) |
                       ((u32)t->fmt << 26) | (t->transp ? (1u << 29) : 0);
        toff += t->size;
        if (t->npal) {
            poff = (poff + 15) & ~15u;
            copy16(PALVRAM + poff / 2, t->pal, t->npal * 2);
            tex_pal[i] = t->fmt == 2 ? poff >> 3 : poff >> 4;
            poff += t->npal * 2;
        }
    }
    /* the three puff colourings share one 2bpp texture */
    for (int k = 0; k < 3; k++) {
        poff = (poff + 15) & ~15u;
        copy16(PALVRAM + poff / 2, puff_pals[k], 8);
        puff_pal_base[k] = poff >> 3;
        poff += 8;
    }
    /* the flame: A3I5 32x32 in bank B (texture slot 1), rewritten every frame */
    poff = (poff + 15) & ~15u;
    {   /* NPAL copies of the flame palette: orange, easing to blue, easing to purple */
        static const u8 key[3][4][3] = {
            { {31, 29, 19}, {31, 23, 7}, {31, 28, 17}, {31, 13, 2} },     /* orange (the page's) */
            { {24, 30, 31}, {8, 20, 31}, {18, 27, 31}, {2, 8, 28} },      /* blue */
            { {31, 24, 31}, {22, 8, 31}, {28, 18, 31}, {14, 2, 24} } };   /* purple */
        for (int s = 0; s < NPAL; s++) {
            int k = s / NSTEP < 2 ? s / NSTEP : 1, f = s - k * NSTEP;   /* between key k and k+1, f/NSTEP of the way */
            u16 pal[32] = { 0 };
            for (int i = 0; i < 4; i++) {
                const u8 *a = key[k][i], *b = key[k + 1][i];
                pal[i] = RGB15(a[0] + (b[0] - a[0]) * f / NSTEP, a[1] + (b[1] - a[1]) * f / NSTEP, a[2] + (b[2] - a[2]) * f / NSTEP);
            }
            copy16(PALVRAM + (poff + s * 64) / 2, pal, 64);
        }
    }
    fire_pal = fire_pal0 = poff >> 4;
    fire_param = (0x20000 >> 3) | (size_code(32) << 20) | (size_code(32) << 23) | (1u << 26);
    memset(fire_px, 0, sizeof fire_px);
    copy16((vu16 *)VRAM_B, fire_px, sizeof fire_px);
    vramSetBankA(VRAM_A_TEXTURE_SLOT0);
    vramSetBankB(VRAM_B_TEXTURE_SLOT1);
    vramSetBankE(VRAM_E_TEX_PALETTE);
}

static void vblank(void)
{
    vblanks++;
    if (fire_dirty) {   /* the 3D engine starts on the next frame at line 214: safe to swap bank B now */
        vramSetBankB(VRAM_B_LCD);
        u32 *d = (u32 *)VRAM_B; const u32 *s = (const u32 *)fire_px;
        for (int i = 0; i < 32 * 32 / 4; i++) d[i] = s[i];
        vramSetBankB(VRAM_B_TEXTURE_SLOT1);
        fire_dirty = 0;
    }
}

static inline void bind_tex(int t)
{
    if (t < 0) { GFX_TEX_FORMAT = 0; return; }
    GFX_TEX_FORMAT = tex_param[t];
    GFX_PAL_FORMAT = tex_pal[t];
}

/* ------------------------------------------------------------------ static room: display lists with live vertex colours */
static u32 *slist[NUM_SBATCHES];
static void build_static_lists(void)
{
    for (int b = 0; b < NUM_SBATCHES; b++) {
        const SBatch *sb = &static_batches[b];
        u32 n = 2 + sb->count * 5;
        u32 *l = malloc((n + 1) * 4);
        l[0] = n;
        l[1] = FIFO_COMMAND_PACK(FIFO_BEGIN, FIFO_NOP, FIFO_NOP, FIFO_NOP);
        l[2] = sb->prim == 4 ? GL_QUADS : GL_TRIANGLES;
        for (int i = 0; i < sb->count; i++) {
            const SVert *v = &static_verts[sb->first + i];
            u32 *w = l + 3 + i * 5;
            w[0] = FIFO_COMMAND_PACK(FIFO_COLOR, FIFO_TEX_COORD, FIFO_VERTEX16, FIFO_NOP);
            w[1] = 0x7fff;
            w[2] = ((u32)(u16)v->t << 16) | (u16)v->s;
            w[3] = ((u32)(u16)v->y << 16) | (u16)v->x;
            w[4] = (u16)v->z;
        }
        slist[b] = l;
    }
}

typedef struct { int r, g, b; } I3;
static I3 L_amb, L_fill, L_fire, L_mantel, L_glow;   /* light colours x intensity, Q8 */
static int L_decor;   /* decorations' brightness, Q8: follows the fire */
static float fire_rgb[3], fire_int, mantel_int, amb_int;

static void hsl2rgb(float h, float s, float l, float *o)
{
    float q = l < .5f ? l * (1 + s) : l + s - l * s, p = 2 * l - q;
    for (int k = 0; k < 3; k++) {
        float t = h + (1 - k) / 3.0f;
        if (t < 0) t += 1;
        if (t > 1) t -= 1;
        o[k] = t < 1 / 6.0f ? p + (q - p) * 6 * t : t < .5f ? q : t < 2 / 3.0f ? p + (q - p) * (2 / 3.0f - t) * 6 : p;
    }
}
static I3 q8(float r, float g, float b) { I3 c = { (int)(r * 256), (int)(g * 256), (int)(b * 256) }; return c; }

static u32 inv31[1024];   /* 31/m in Q16 */
static void relight_static(float glow, float decor)
{
    if (!inv31[1023]) for (int m = 1; m < 1024; m++) inv31[m] = (31u << 16) / m;
    L_decor = (int)(clampf(decor, 0, 1) * 256);
    L_amb = q8(tint3(.44f, .3f, .5f) * amb_int, tint3(.44f, .42f, .3f) * amb_int, tint3(.72f, .85f, .85f) * amb_int);
    L_fill = q8(.5f * .25f, .565f * .25f, 1.0f * .25f);
    L_fire = q8(fire_rgb[0] * fire_int, fire_rgb[1] * fire_int, fire_rgb[2] * fire_int);
    L_mantel = q8(tint3(1, .3f, .75f) * mantel_int, tint3(.69f, .45f, .3f) * mantel_int, tint3(.44f, 1, 1) * mantel_int);
    L_glow = q8(tint3(1.2f, .3f, .9f) * glow, tint3(.36f, .36f, .3f) * glow, tint3(.06f, 1.3f, 1.1f) * glow);
    for (int b = 0; b < NUM_SBATCHES; b++) {
        const SBatch *sb = &static_batches[b];
        u32 *w = slist[b] + 4;
        const SVert *v = &static_verts[sb->first];
        int mode = sb->mode;
        for (int i = 0; i < sb->count; i++, v++, w += 5) {
            int r, g, bl;
            if (mode == MODE_BASIC) { r = v->r >> 3; g = v->g >> 3; bl = v->b >> 3; }
            else if (mode == MODE_DECOR) { r = (v->r * L_decor) >> 11; g = (v->g * L_decor) >> 11; bl = (v->b * L_decor) >> 11; }
            else {
                int ir = L_amb.r + ((L_fill.r * v->fill + L_fire.r * v->fire + L_mantel.r * v->mantel) >> 8);
                int ig = L_amb.g + ((L_fill.g * v->fill + L_fire.g * v->fire + L_mantel.g * v->mantel) >> 8);
                int ib = L_amb.b + ((L_fill.b * v->fill + L_fire.b * v->fire + L_mantel.b * v->mantel) >> 8);
                if (mode == MODE_GLOW) { ir += L_glow.r; ig += L_glow.g; ib += L_glow.b; }
                r = (v->r * ir) >> 11; g = (v->g * ig) >> 11; bl = (v->b * ib) >> 11;
                int m = r > g ? r : g; if (bl > m) m = bl;
                if (m > 31) {   /* too bright: scale all three down together so the light keeps its colour */
                    int k = inv31[m < 1023 ? m : 1023];
                    r = (r * k) >> 16; g = (g * k) >> 16; bl = (bl * k) >> 16;
                }
            }
            *w = r | (g << 5) | (bl << 10);
        }
    }
}

static void draw_static(void)
{
    glPushMatrix();
    glScalef32(inttof32(64), inttof32(64), inttof32(64));
    for (int b = 0; b < NUM_SBATCHES; b++) {
        const SBatch *sb = &static_batches[b];
        glPolyFmt(POLY_ALPHA(sb->alpha) | POLY_CULL_NONE | POLY_ID(0));
        bind_tex(sb->tex);
        glCallList(slist[b]);
    }
    glPopMatrix(1);
}

/* ------------------------------------------------------------------ throwables */
static u32 *plist[NUM_ITEM_PARTS][2];    /* per part: triangles, quads */
static void build_item_lists(void)
{
    int nparts = 0;
    for (int t = 0; t < NUM_ITEM_TYPES; t++) nparts += item_types[t].nparts;
    for (int p = 0; p < nparts; p++) {
        const IPart *ip = &item_parts[p];
        for (int k = 0; k < 2; k++) {
            int first = k ? ip->first4 : ip->first3, count = k ? ip->count4 : ip->count3;
            if (!count) { plist[p][k] = 0; continue; }
            u32 n = 2 + count * 5;
            u32 *l = malloc((n + 1) * 4);
            l[0] = n;
            l[1] = FIFO_COMMAND_PACK(FIFO_BEGIN, FIFO_NOP, FIFO_NOP, FIFO_NOP);
            l[2] = k ? GL_QUADS : GL_TRIANGLES;
            for (int i = 0; i < count; i++) {
                const IVert *v = &item_verts[first + i];
                u32 *w = l + 3 + i * 5;
                w[0] = FIFO_COMMAND_PACK(FIFO_NORMAL, FIFO_TEX_COORD, FIFO_VERTEX16, FIFO_NOP);
                w[1] = v->n;
                w[2] = ((u32)(u16)v->t << 16) | (u16)v->s;
                w[3] = ((u32)(u16)v->y << 16) | (u16)v->x;
                w[4] = (u16)v->z;
            }
            plist[p][k] = l;
        }
    }
}

enum { ST_REST, ST_FLY, ST_BURN, ST_GONE };
typedef struct {
    int type, slot, hidden;  /* slot: 0..4 hearth slot, -1 otherwise; hidden: lives only in the tray until thrown */
    int locked;              /* the blue and purple fairies: not in the tray until earned */
    int state;
    float x, y, z, vx, vy, vz;
    float rx, ry, rz, sx, sy, sz;   /* rotation and spin */
    float r, t, dur, scale, wait;
    float restx, resty, restz, homex, homey, homez;
} Item;
#define NUM_ITEMS NUM_TRAY
static Item items[NUM_ITEMS];
static Item mantel_ocarina;   /* always on the mantel, as on the page */
static Item mantel_fairy;     /* a fairy bottle beside the shield */

static void spark(float x, float y, float z, float power, u16 col);
static void ember(void);
static u16 fire_spark(void);
static void crackle(int n);
static void whoosh(void);

static void spawn_slot(Item *it, int drop)
{
    it->state = drop ? ST_FLY : ST_REST;
    it->x = SLOT_X[it->slot]; it->y = drop ? 80 : HEARTH + it->r; it->z = 17;
    it->vx = it->vy = it->vz = 0;
    it->rx = it->rz = 0; it->ry = (frand() - .5f) * .6f;
    it->sx = it->sy = it->sz = 0;
    it->scale = 1;
}
static void init_items(void)
{
    for (int k = 0; k < NUM_TRAY; k++) {
        Item *it = &items[k];
        memset(it, 0, sizeof *it);
        it->type = tray[k].type;
        const IType *ty = &item_types[it->type];
        it->r = ty->r16 / 16.0f; it->scale = 1; it->slot = -1;
        if (tray[k].kind == TRAY_SLOT) { it->slot = tray[k].slot; spawn_slot(it, 0); }
        else if (tray[k].kind == TRAY_PEAR) {
            it->homex = it->x = ty->hx / 16.0f; it->homey = it->y = ty->hy / 16.0f; it->homez = it->z = ty->hz / 16.0f;
            it->state = ST_REST;
            if (it->type == IT_OCARINA) {   /* the one on the mantel stays put; the tray throws a copy of it */
                it->ry = -14 * 3.14159265f / 180; it->rz = .08f; it->hidden = 1;
            }
        } else {   /* waits off screen, below the hearth, in line with its place in the tray */
            it->hidden = 1; it->state = ST_REST;
            it->homex = (tray[k].x - 128) / 2.7f;
            if (earned(it->type)) { it->locked = 1; it->state = ST_GONE; }   /* appears when earned */
        }
    }
}

static void init_mantel_ocarina(void)
{
    Item *it = &mantel_ocarina;
    const IType *ty = &item_types[IT_OCARINA];
    memset(it, 0, sizeof *it);
    it->type = IT_OCARINA; it->slot = -1; it->state = ST_REST; it->scale = 1;
    it->r = ty->r16 / 16.0f;
    it->x = ty->hx / 16.0f; it->y = ty->hy / 16.0f; it->z = ty->hz / 16.0f;
    it->ry = -14 * 3.14159265f / 180; it->rz = .08f;
    it = &mantel_fairy;
    memset(it, 0, sizeof *it);
    it->type = IT_FAIRY; it->slot = -1; it->state = ST_REST; it->scale = 1;
    it->r = item_types[IT_FAIRY].r16 / 16.0f;
    it->x = 44; it->y = 110 + it->r; it->z = -6; it->ry = .3f;
}

static int in_opening(float x, float y, float pad)
{
    if (y < HEARTH - 1) return 0;
    int inside = 0;
    for (int i = 0, j = 6; i < 7; j = i++) {
        float xi = OPENING[i][0], yi = OPENING[i][1], xj = OPENING[j][0], yj = OPENING[j][1];
        if ((yi > y) != (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside && fabsf(x) < 42 - pad && y < 75 - pad;
}

static void throw_at(Item *it, float tx)
{
    float T = .75f;
    float gx = clampf(tx, -60, 60), gy = 30, gz = -6;
    if (it->y > 60) {   /* from the mantel: hop out in front of the beam and drop in through the arch */
        it->z = 14; T = .9f; gz = -4; gx = clampf(tx, -20, 24);
    }
    it->vx = (gx - it->x) / T; it->vy = (gy - it->y) / T - .5f * G * T; it->vz = (gz - it->z) / T;
    it->sx = frand() * 8 - 4; it->sy = frand() * 8 - 4; it->sz = frand() * 8 - 4;
    it->state = ST_FLY;
}

static void sprite_quad(float x, float y, float z, float half, float rot, int texsize);
/* the blue or purple fairy, out of its bottle: rises, loops round the arch, dives into the fire */
#define WISP_RISE 0.6f
#define WISP_LOOP 2.4f
#define WISP_DIVE 0.5f
static struct { int active, kind; float t, x, y, z, x0, y0, z0; } wisp;
static u16 wisp_col(int k) { return k == 1 ? RGB15(12, 22, 31) : RGB15(24, 12, 31); }
static void wisp_path(float t, float *x, float *y, float *z)
{   /* a loop and a quarter round the fireplace opening, starting and ending at the top */
    const float cx = 4, cy = 52, rx = 50, ry = 34, cz = 16;
    float a = 1.5707963f + (t / WISP_LOOP) * 6.2831853f * 1.25f;
    *x = cx + cosf(a) * rx; *y = cy + sinf(a) * ry; *z = cz + sinf(a * 2) * 4;
}
static void tick_wisp(float dt)
{
    if (!wisp.active) return;
    wisp.t += dt;
    float t = wisp.t, x, y, z;
    if (t < WISP_RISE) {   /* out of the bottle up to the top of the loop */
        float k = t / WISP_RISE, e = k * k * (3 - 2 * k);
        float tx, ty, tz; wisp_path(0, &tx, &ty, &tz);
        x = wisp.x0 + (tx - wisp.x0) * e; y = wisp.y0 + (ty - wisp.y0) * e + sinf(k * 3.14159f) * 8; z = wisp.z0 + (tz - wisp.z0) * e;
    } else if (t < WISP_RISE + WISP_LOOP) wisp_path(t - WISP_RISE, &x, &y, &z);
    else if (t < WISP_RISE + WISP_LOOP + WISP_DIVE) {   /* into the heart of the fire */
        float k = (t - WISP_RISE - WISP_LOOP) / WISP_DIVE, e = k * k;
        float sx, sy, sz; wisp_path(WISP_LOOP, &sx, &sy, &sz);
        x = sx + (4 - sx) * e; y = sy + (36 - sy) * e; z = sz + (-12 - sz) * e;
    } else {   /* in: the fire takes its colour */
        wisp.active = 0;
        if (wisp.kind >= boost_kind) boost_kind = wisp.kind;
        heat = BOOST_START; last_feed = now_s;
        for (int i = 0; i < 70; i++) spark(4, 36, -12, 1.6f, frand() < .6f ? wisp_col(wisp.kind) : RGB15(31, 31, 31));
        for (int i = 0; i < 12; i++) ember();
        crackle(8);
        return;
    }
    wisp.x = x; wisp.y = y; wisp.z = z;
    if (frand() < dt * 40) spark(x, y, z, .12f, frand() < .5f ? wisp_col(wisp.kind) : RGB15(31, 31, 31));   /* a sparkle trail */
}
static void draw_fairy_sprite(float x, float y, float z, int kind, float s, int id)
{   /* a halo, four beating wings and a white heart, s = size */
    float t = now_s;
    glPolyFmt(POLY_ALPHA(26 + (int)(4 * sinf(t * 9))) | POLY_CULL_NONE | POLY_ID(id));
    GFX_TEX_FORMAT = tex_param[TEX_FAIRYGLOW]; GFX_PAL_FORMAT = tex_pal[TEX_FAIRYGLOW];
    glColor(wisp_col(kind));
    sprite_quad(x, y, z, 9 * s, 0, 32);
    GFX_TEX_FORMAT = 0;
    glPolyFmt(POLY_ALPHA(22) | POLY_CULL_NONE | POLY_ID(id + 1));
    glColor(kind == 1 ? RGB15(22, 28, 31) : RGB15(28, 22, 31));
    float beat = .55f + .35f * sinf(t * 30);
    for (int w = 0; w < 4; w++) {
        float sx = w < 2 ? 1 : -1, up = (w & 1) ? -.5f : 1;
        float rot = sx * (up > 0 ? .7f : 2.1f) * beat;
        float len = (up > 0 ? 4.5f : 3.1f) * s;
        sprite_quad(x + sx * len * .7f, y + up * len * .5f, z - .2f, len * .45f, rot, 16);
    }
    glPolyFmt(POLY_ALPHA(31) | POLY_CULL_NONE | POLY_ID(id + 2));
    glColor(RGB15(31, 31, 31));
    sprite_quad(x, y, z + .3f, 1.6f * s, .785f, 16);
}

/* now and then during a boost the fairy slips out of the fire: the fire goes back to red and the
   fairy floats round the room. An empty bottle thrown into the fire catches it and brings its
   colour back; miss it and it flies away. */
static int paused;   /* defined with the sound state below */
static struct { int active, catching, kind; float t, x, y, z, ph, tx, ty, tz, ct, saved; } loose;
#ifdef DEMO_FAIRY
static float loose_wait = 3;   /* test builds: escapes soon and every time */
#else
static float loose_wait = 10;
#endif
static void unlock(int type);
static void lock_type(int type)
{
    for (int i = 0; i < NUM_ITEMS; i++) if (items[i].type == type && items[i].state == ST_REST) { items[i].locked = 1; items[i].state = ST_GONE; }
}
static void tick_loose(float dt)
{
    if (!loose.active) {
        if (!boost_kind || wisp.active || paused) return;
        if ((loose_wait -= dt) > 0) return;
        loose_wait = 12 + frand() * 8;
#ifndef DEMO_FAIRY
        if (frand() < .5f) return;   /* not every time */
#endif
        loose.active = 1; loose.catching = 0; loose.t = 0; loose.ph = frand() * 6;
        loose.kind = boost_kind; loose.saved = heat;
        loose.x = 4; loose.y = 38; loose.z = -10;
        boost_kind = 0;   /* its colour leaves with it: the fire is red again */
        unlock(IT_BOTTLE);
        for (int i = 0; i < 30; i++) spark(4, 40, -10, .7f, wisp_col(loose.kind));
        crackle(4);
        return;
    }
    loose.t += dt;
    int kind = loose.kind;
    if (loose.catching) {   /* into the bottle */
        loose.ct += dt;
        float k = fminf_(1, loose.ct / .6f), e = k * k;
        loose.x += (loose.tx - loose.x) * e; loose.y += (loose.ty - loose.y) * e; loose.z += (loose.tz - loose.z) * e;
        if (k >= 1) {   /* caught, and back in the fire: its colour returns */
            loose.active = 0;
            boost_kind = kind;
            heat = fmaxf_(loose.saved, BOOST_START); last_feed = now_s;
            for (int i = 0; i < 60; i++) spark(loose.tx, loose.ty, loose.tz, 1.4f, frand() < .6f ? wisp_col(kind) : RGB15(31, 31, 31));
            for (int i = 0; i < 10; i++) ember();
            crackle(8);
        }
        return;
    }
    float t = loose.t, ph = loose.ph;
    float wx = 4 + 72 * sinf(t * .37f + ph), wy = 64 + 24 * sinf(t * .61f + ph * 1.7f), wz = 18 + 8 * sinf(t * .5f + ph);
    if (t < 1) {   /* out of the fire */
        float k = t, e = k * k * (3 - 2 * k);
        loose.x = 4 + (wx - 4) * e; loose.y = 38 + (wy - 38) * e; loose.z = -10 + (wz + 10) * e;
    } else if (t < LOOSE_TIME) { loose.x = wx; loose.y = wy; loose.z = wz; }
    else {   /* uncaught: off it goes, up and out of the room */
        loose.y += dt * 60; loose.x += dt * 25 * (loose.x > 4 ? 1 : -1);
        if (loose.y > 150) { loose.active = 0; lock_type(IT_BOTTLE); return; }
    }
    if (frand() < dt * 25) spark(loose.x, loose.y, loose.z, .08f, frand() < .5f ? wisp_col(kind) : RGB15(31, 31, 31));
}

static void draw_wisp(void)
{
    if (!wisp.active && !loose.active) return;
    glPushMatrix();
    glScalef32(inttof32(64), inttof32(64), inttof32(64));
    if (wisp.active) draw_fairy_sprite(wisp.x, wisp.y, wisp.z, wisp.kind, 1, 43);
    if (loose.active) draw_fairy_sprite(loose.x, loose.y, loose.z, loose.kind, .55f, 47);
    glPopMatrix(1);
}

static void ignite(Item *it)
{
    it->state = ST_BURN; it->t = 0; it->dur = BURN[it->type];
    it->restx = clampf(it->x, -16, 22); it->resty = 28 + it->r * .5f; it->restz = -14 + frand() * 4;
    if (!earned(it->type)) heat = fminf_(1, heat + FUEL[it->type] * FEED);
    last_feed = now_s;
    for (int i = 0; i < 26; i++) spark(it->restx, it->resty, it->restz, 1, fire_spark());
    for (int i = 0; i < 8; i++) ember();
    if (it->type == IT_BOTTLE && loose.active && !loose.catching) {   /* the loose fairy is drawn into the bottle */
        loose.catching = 1; loose.ct = 0;
        loose.tx = it->restx; loose.ty = it->resty; loose.tz = it->restz + 4;
    }
    if (is_fairy(it->type)) {
        u16 fc = it->type == IT_FAIRY_BLUE ? RGB15(12, 22, 31) : it->type == IT_FAIRY_PURPLE ? RGB15(24, 12, 31) : RGB15(31, 17, 29);
        for (int i = 0; i < 50; i++) spark(it->restx, it->resty, it->restz, 1.3f, frand() < .6f ? fc : RGB15(31, 31, 31));
        int k = it->type == IT_FAIRY_BLUE ? 1 : it->type == IT_FAIRY_PURPLE ? 2 : 0;
        if (k) {   /* the fairy flies out, circles the fireplace, then dives in and recolours the fire */
            wisp.active = 1; wisp.kind = k; wisp.t = 0;
            wisp.x0 = it->restx; wisp.y0 = it->resty; wisp.z0 = it->restz + 6;
            wisp.x = wisp.x0; wisp.y = wisp.y0; wisp.z = wisp.z0;
        }
    }
    if (it->type == IT_BOMB) {   /* a big bang: a burst of sparks, the bomb itself is gone at once */
        for (int i = 0; i < 90; i++) spark(it->restx, it->resty, it->restz, 2.2f, frand() < .5f ? RGB15(31, 31, 20) : RGB15(31, 14, 4));
        for (int i = 0; i < 16; i++) ember();
        it->dur = .15f;
        crackle(14);
    }
    crackle(5);
}

static void recycle(Item *it)
{
    it->state = ST_GONE;
    it->wait = it->slot >= 0 || it->hidden ? 1.2f : 6.0f;
    if (earned(it->type)) it->locked = 1;   /* used up: earn it again */
}

static void step(Item *it, float dt)
{
    if (it->state == ST_FLY) {
        float pz = it->z;
        it->vy += G * dt;
        it->x += it->vx * dt; it->y += it->vy * dt; it->z += it->vz * dt;
        it->rx += it->sx * dt; it->ry += it->sy * dt; it->rz += it->sz * dt;
        float wallZ = fabsf(it->x) <= 64 ? 0 : -18;
        if (pz >= wallZ && it->z < wallZ && !(wallZ == 0 && in_opening(it->x, it->y, it->r * .6f))) {
            it->z = wallZ + .5f; it->vz = fabsf(it->vz) * .35f; it->vx *= .6f; crackle(1);
        }
        if (it->z < -3 && fabsf(it->x) < 42) {
            if (it->z < -30) { it->z = -30; it->vz *= -.3f; }
            if (it->y < 34 || it->z < -24) { ignite(it); return; }
        }
        if (it->z > -36 && it->z <= 24 && fabsf(it->x) < 96 && it->y - it->r < HEARTH && it->vy < 0) {
            it->y = HEARTH + it->r; it->vy *= -.3f; it->vx *= .6f; it->vz *= .6f;
            it->sx *= .5f; it->sy *= .5f; it->sz *= .5f;
            if (sqrtf(it->vx * it->vx + it->vy * it->vy + it->vz * it->vz) < 12) { it->state = ST_REST; it->vx = it->vy = it->vz = 0; }
        }
        if (it->y < -80) recycle(it);
    } else if (it->state == ST_BURN) {
        it->t += dt;
        float k = fminf_(1, it->t / it->dur), a = fminf_(1, dt * 8);
        it->x += (it->restx - it->x) * a; it->y += (it->resty - it->y) * a; it->z += (it->restz - it->z) * a;
        it->scale = k < .6f ? 1 : 1 - (k - .6f) / .4f * .95f;
        if (frand() < dt * 20) spark(it->x, it->y, it->z, .5f, fire_spark());
        if (k >= 1) recycle(it);
    }
}

static void tick_items(float raw)
{
    for (int i = 0; i < NUM_ITEMS; i++) {
        Item *it = &items[i];
        if (it->state != ST_GONE || it->locked) continue;
        it->wait -= raw;
        if (it->wait > 0) continue;
        if (it->slot >= 0) spawn_slot(it, 1);
        else if (it->hidden) { it->state = ST_REST; it->scale = 1; }
        else {   /* the pears come back home, dropping in from above */
            it->x = it->homex; it->y = it->homey + 60; it->z = it->homez;
            it->rx = it->ry = it->rz = 0; it->sx = it->sy = it->sz = 0; it->vx = it->vy = it->vz = 0;
            it->scale = 1; it->state = ST_FLY;
        }
    }
    float st = fminf_(.25f, raw);
    int sub = (int)ceilf(st / .02f);
    if (sub < 1) sub = 1;
    for (int k = 0; k < sub; k++)
        for (int i = 0; i < NUM_ITEMS; i++) step(&items[i], st / sub);
}

static inline int ang(float rad) { return (int)(rad * (DEGREES_IN_CIRCLE / 6.2831853f)); }
static inline u16 col15(float r, float g, float b)
{
    int R = (int)(r * 31 + .5f), Gc = (int)(g * 31 + .5f), B = (int)(b * 31 + .5f);
    return (R > 31 ? 31 : R < 0 ? 0 : R) | (Gc > 31 ? 31 : Gc < 0 ? 0 : Gc) << 5 | (B > 31 ? 31 : B < 0 ? 0 : B) << 10;
}
static inline void c15f(u16 c, float *o) { o[0] = (c & 31) / 31.0f; o[1] = (c >> 5 & 31) / 31.0f; o[2] = (c >> 10 & 31) / 31.0f; }
static inline v10 fv10(float f) { return (v10)(int)(clampf(f, -.998f, .998f) * 512); }

static void set_item_lights(const Item *it)
{
    /* fire: a point light on the page, here a directional light from the fire towards the thing */
    float dx = it->x - 4, dy = it->y - 34, dz = it->z + 6, d = sqrtf(dx * dx + dy * dy + dz * dz) + 1e-3f;
    float att = fmaxf_(0, 1 - d / 300) * fire_int;
    glLight(0, col15(fire_rgb[0] * att, fire_rgb[1] * att, fire_rgb[2] * att), fv10(dx / d), fv10(dy / d), fv10(dz / d));
    glLight(1, col15(.5f * .25f, .565f * .25f, .25f), fv10(0), fv10(-.371f), fv10(-.928f));
    dx = it->x; dy = it->y - 112; dz = it->z - 26; d = sqrtf(dx * dx + dy * dy + dz * dz) + 1e-3f;
    att = fmaxf_(0, 1 - d / 110) * mantel_int;
    glLight(2, col15(1 * att, .69f * att, .44f * att), fv10(dx / d), fv10(dy / d), fv10(dz / d));
}

static void draw_fairy(const Item *it, int glass_pass);
static void draw_item(const Item *it, int translucent_pass)
{
    if (it->state == ST_GONE || (it->hidden && it->state == ST_REST)) return;
    const IType *ty = &item_types[it->type];
    float k = it->state == ST_BURN ? fminf_(1, it->t / it->dur) : 0;
    float char_k = fminf_(1, k * 1.6f), flick = .6f + .4f * frand();
    if (!translucent_pass) set_item_lights(it);
    glPushMatrix();
    glTranslatef32(floattof32(it->x), floattof32(it->y), floattof32(it->z));
    glRotateXi(ang(it->rx)); glRotateYi(ang(it->ry)); glRotateZi(ang(it->rz));
    float s = 16 * it->scale;
    glPushMatrix();
    glScalef32(floattof32(s), floattof32(s), floattof32(s));
    for (int p = ty->first; p < ty->first + ty->nparts; p++) {
        const IPart *ip = &item_parts[p];
        int trans = ip->alpha < 31;
        if (trans != translucent_pass) continue;
        float base[3], emis[3];
        c15f(ip->color, base); c15f(ip->emis, emis);
        for (int c = 0; c < 3; c++) base[c] += (0.08f * (c == 0) + .03f * (c == 1) + .024f * (c == 2) - base[c]) * char_k;   /* charring to #140806 */
        float burn[3] = { 1, .35f, .05f };
        u32 lights = 0;
        if (ip->lit) {
            float amb[3] = { .44f * amb_int, .44f * amb_int, .72f * amb_int };
            u16 dif = col15(base[0], base[1], base[2]);
            u16 em = col15(base[0] * amb[0] + emis[0] + burn[0] * (1 - k) * flick * (k > 0),
                           base[1] * amb[1] + emis[1] + burn[1] * (1 - k) * flick * (k > 0),
                           base[2] * amb[2] + emis[2] + burn[2] * (1 - k) * flick * (k > 0));
            GFX_DIFFUSE_AMBIENT = dif | BIT(15);
            GFX_SPECULAR_EMISSION = (u32)em << 16;
            lights = POLY_FORMAT_LIGHT0 | POLY_FORMAT_LIGHT1 | POLY_FORMAT_LIGHT2;
        } else {
            GFX_DIFFUSE_AMBIENT = BIT(15);
            GFX_SPECULAR_EMISSION = (u32)col15(base[0], base[1], base[2]) << 16;
        }
        int cull = ip->cull == CULL_BACK ? POLY_CULL_BACK : ip->cull == CULL_FRONT ? POLY_CULL_FRONT : POLY_CULL_NONE;
        glPolyFmt(POLY_ALPHA(ip->alpha) | cull | POLY_ID(trans ? 40 : 1) | lights);
        bind_tex(ip->tex);
        if (plist[p][0]) glCallList(plist[p][0]);
        if (plist[p][1]) glCallList(plist[p][1]);
    }
    glPopMatrix(1);
    if (is_fairy(it->type)) draw_fairy(it, translucent_pass);
    glPopMatrix(1);
}

/* the fairy fluttering inside the bottle: a white spark, a pink/blue/purple halo and four beating wings */
static void quad(float x0, float y0, float x1, float y1, float z)
{
    glBegin(GL_QUADS);
    glTexCoord2t16(0, 0); glVertex3v16(floattov16(x0), floattov16(y1), floattov16(z));
    glTexCoord2t16(0, inttot16(16)); glVertex3v16(floattov16(x0), floattov16(y0), floattov16(z));
    glTexCoord2t16(inttot16(16), inttot16(16)); glVertex3v16(floattov16(x1), floattov16(y0), floattov16(z));
    glTexCoord2t16(inttot16(16), 0); glVertex3v16(floattov16(x1), floattov16(y1), floattov16(z));
}
static void draw_fairy(const Item *it, int translucent_pass)
{
    float t = now_s + it->slot * 3.1f;
    float fx = sinf(t * 1.7f) * .9f, fy = -.4f + sinf(t * 2.3f) * 1.1f, fz = cosf(t * 1.3f) * .6f;
    float s = 1.45f * it->scale;
    glPushMatrix();
    glRotateZi(ang(-.35f));
    glScalef32(floattof32(s), floattof32(s), floattof32(s));   /* bottle-local units from here */
    glTranslatef32(floattof32(fx), floattof32(fy), floattof32(fz));
    if (!translucent_pass) {
        /* bright core */
        glPolyFmt(POLY_ALPHA(31) | POLY_CULL_NONE | POLY_ID(2));
        bind_tex(-1);
        glColor(RGB15(31, 31, 31));
        quad(-.7f, -.7f, .7f, .7f, .2f);
    } else {
        float burn = it->state == ST_BURN ? 1 - fminf_(1, it->t / it->dur) : 1;
        int a = (int)((26 + 5 * sinf(t * 6)) * burn);
        if (a < 1) { glPopMatrix(1); return; }
        glPolyFmt(POLY_ALPHA(a) | POLY_CULL_NONE | POLY_ID(41));
        GFX_TEX_FORMAT = tex_param[TEX_FAIRYGLOW]; GFX_PAL_FORMAT = tex_pal[TEX_FAIRYGLOW];
        glColor(it->type == IT_FAIRY_BLUE ? RGB15(12, 22, 31) : it->type == IT_FAIRY_PURPLE ? RGB15(24, 12, 31) : RGB15(31, 19, 30));
        glBegin(GL_QUADS);
        int S = inttot16(32);
        glTexCoord2t16(0, 0); glVertex3v16(floattov16(-3.5f), floattov16(3.5f), floattov16(.6f));
        glTexCoord2t16(0, S); glVertex3v16(floattov16(-3.5f), floattov16(-3.5f), floattov16(.6f));
        glTexCoord2t16(S, S); glVertex3v16(floattov16(3.5f), floattov16(-3.5f), floattov16(.6f));
        glTexCoord2t16(S, 0); glVertex3v16(floattov16(3.5f), floattov16(3.5f), floattov16(.6f));
        /* wings */
        bind_tex(-1);
        glPolyFmt(POLY_ALPHA((int)(24 * burn) + 1) | POLY_CULL_NONE | POLY_ID(42));
        glColor(it->type == IT_FAIRY_BLUE ? RGB15(22, 28, 31) : it->type == IT_FAIRY_PURPLE ? RGB15(28, 22, 31) : RGB15(31, 25, 30));
        float beat = sinf(t * 28) * .9f;
        static const float W[4][3] = { { 1, .5f, 2.4f }, { 1, -.4f, 1.6f }, { -1, .5f, 2.4f }, { -1, -.4f, 1.6f } };
        for (int w = 0; w < 4; w++) {
            float sx = W[w][0], sy = W[w][1], len = W[w][2];
            float rot = -sx * (sy > 0 ? .8f : 2.2f);
            float squash = cosf(beat);   /* the flap, seen face-on */
            float cx = sx * .6f, cy = sy * .4f;
            float ux = -sinf(rot), uy = cosf(rot), px_ = cosf(rot) * squash, py_ = sinf(rot) * squash;
            float hw = len * .25f;
            glBegin(GL_QUADS);
            glVertex3v16(floattov16(cx - px_ * hw), floattov16(cy - py_ * hw), floattov16(.1f));
            glVertex3v16(floattov16(cx + px_ * hw), floattov16(cy + py_ * hw), floattov16(.1f));
            glVertex3v16(floattov16(cx + px_ * hw + ux * len), floattov16(cy + py_ * hw + uy * len), floattov16(.1f));
            glVertex3v16(floattov16(cx - px_ * hw + ux * len), floattov16(cy - py_ * hw + uy * len), floattov16(.1f));
        }
    }
    glPopMatrix(1);
}

/* ------------------------------------------------------------------ particles: embers, sparks, smoke puffs */
typedef struct { float x, y, z, vx, vy, vz, life, max, size, ph, rot, spin; u16 col; u8 kind; } Part;
#define NEMBER 40
#define NSPARK 80
#define NPUFF 14
static Part embers[NEMBER], sparks[NSPARK], puffs[NPUFF];
static Part *free_part(Part *a, int n) { for (int i = 0; i < n; i++) if (a[i].life <= 0) return &a[i]; return 0; }

static u16 fire_spark(void)
{
    return col15(tint3(1, .55f, .95f), tint3(.8f, .85f, .55f), tint3(.3f, 1, 1));
}
static void ember(void)
{
    Part *s = free_part(embers, NEMBER);
    if (!s) return;
    s->x = 4 + (frand() - .5f) * 64; s->y = 26 + frand() * 36; s->z = -20 + frand() * 6;
    s->vx = (frand() - .5f) * 2; s->vy = 2 + frand() * 4 + 4 * shown; s->vz = 0;
    s->max = s->life = 4 + frand() * 3; s->size = 2.4f + frand() * 1.4f; s->ph = frand() * 6;
    s->col = tint_t > 1.5f ? (frand() < .5f ? RGB15(24, 12, 31) : RGB15(30, 22, 31))
           : tint_t > .5f ? (frand() < .5f ? RGB15(10, 22, 31) : RGB15(20, 28, 31))
                          : (frand() < .5f ? RGB15(31, 20, 5) : RGB15(31, 24, 7));
}
static void spark(float x, float y, float z, float power, u16 col)
{
    Part *s = free_part(sparks, NSPARK);
    if (!s) return;
    s->x = x; s->y = y; s->z = z; s->col = col;
    s->vx = (frand() - .5f) * 50 * power; s->vy = 30 + frand() * 70 * power; s->vz = (frand() - .3f) * 20;
    s->max = s->life = .6f + frand() * .8f; s->size = 1.3f + frand() * 1.2f;
}
static void puff(void)
{
    Part *s = free_part(puffs, NPUFF);
    if (!s) return;
    s->kind = shown > .8f ? 2 : frand() < .3f ? 1 : 0;
    s->x = 4 + (frand() < .5f ? -1 : 1) * (4 + frand() * 8); s->y = 52 + 6 * shown; s->z = -24;
    s->vx = (frand() - .5f) * 2; s->vy = 3 + 3 * shown; s->vz = 0;
    s->max = s->life = 3.4f; s->size = 12 + 7 * shown + frand() * 3;
    s->rot = (frand() - .5f) * .8f; s->spin = (frand() - .5f) * .3f;
}
static void update_particles(float dt)
{
    for (int i = 0; i < NEMBER; i++) {
        Part *s = &embers[i];
        if (s->life <= 0) continue;
        s->life -= dt; s->x += s->vx * dt + sinf(now_s * 2 + s->ph) * dt * 4; s->y += s->vy * dt;
    }
    for (int i = 0; i < NSPARK; i++) {
        Part *s = &sparks[i];
        if (s->life <= 0) continue;
        s->life -= dt; s->vy -= 50 * dt; s->x += s->vx * dt; s->y += s->vy * dt; s->z += s->vz * dt;
    }
    for (int i = 0; i < NPUFF; i++) {
        Part *s = &puffs[i];
        if (s->life <= 0) continue;
        s->life -= dt; s->x += s->vx * dt; s->y += s->vy * dt; s->rot += s->spin * dt;
    }
}

static int poly_id = 3;
static inline int next_id(void) { poly_id = poly_id >= 62 ? 3 : poly_id + 1; return poly_id; }
static void sprite_quad(float x, float y, float z, float half, float rot, int texsize)
{
    float c = cosf(rot) * half, s = sinf(rot) * half;
    int T = inttot16(texsize);
    /* camera looks straight down -z, so a quad in the xy plane faces it */
    glBegin(GL_QUADS);
    glTexCoord2t16(0, 0); glVertex3v16(floattov16((x - c - s) / 64), floattov16((y + c - s) / 64), floattov16(z / 64));
    glTexCoord2t16(0, T); glVertex3v16(floattov16((x - c + s) / 64), floattov16((y - c - s) / 64), floattov16(z / 64));
    glTexCoord2t16(T, T); glVertex3v16(floattov16((x + c + s) / 64), floattov16((y - c + s) / 64), floattov16(z / 64));
    glTexCoord2t16(T, 0); glVertex3v16(floattov16((x + c - s) / 64), floattov16((y + c + s) / 64), floattov16(z / 64));
}
static void draw_particles(void)
{
    glPushMatrix();
    glScalef32(inttof32(64), inttof32(64), inttof32(64));
    /* puffs first: they sit behind the sparks */
    GFX_TEX_FORMAT = tex_param[TEX_PUFF];
    u16 puff_col = col15(tint3(1, .6f, .9f), tint3(1, .8f, .6f), tint3(1, 1, 1));
    for (int i = 0; i < NPUFF; i++) {
        Part *s = &puffs[i];
        if (s->life <= 0) continue;
        float k = 1 - s->life / s->max;
        float op = fminf_(fminf_(k / .15f, 1), (1 - k) / .45f);
        int a = (int)(op * 31);
        if (a < 1) continue;
        GFX_PAL_FORMAT = puff_pal_base[s->kind];
        glPolyFmt(POLY_ALPHA(a) | POLY_CULL_NONE | POLY_ID(next_id()));
        glColor(puff_col);   /* tinted by the fire */
        sprite_quad(s->x, s->y, s->z, s->size * (.45f + .7f * k) / 2, s->rot, 32);
    }
    GFX_TEX_FORMAT = tex_param[TEX_EMBER]; GFX_PAL_FORMAT = tex_pal[TEX_EMBER];
    for (int i = 0; i < NEMBER; i++) {
        Part *s = &embers[i];
        if (s->life <= 0) continue;
        float op = fminf_(fminf_(1, s->life / (s->max * .35f)), (s->max - s->life) / .4f);
        int a = (int)(op * 31);
        if (a < 1) continue;
        glPolyFmt(POLY_ALPHA(a) | POLY_CULL_NONE | POLY_ID(next_id()));
        glColor(s->col);
        sprite_quad(s->x, s->y, s->z, s->size * (.85f + .15f * sinf(now_s * 5 + s->ph)) / 2, 0, 16);
    }
    for (int i = 0; i < NSPARK; i++) {
        Part *s = &sparks[i];
        if (s->life <= 0) continue;
        int a = (int)(s->life / s->max * 31);
        if (a < 1) continue;
        glPolyFmt(POLY_ALPHA(a) | POLY_CULL_NONE | POLY_ID(next_id()));
        glColor(s->col);
        sprite_quad(s->x, s->y, s->z, s->size / 2, 0, 16);
    }
    glPopMatrix(1);
}

/* ------------------------------------------------------------------ the cartoon flame (the page's shader, on the CPU) */
#define FS 32
#define FIRE_SPEED 1.6f   /* the flame's motion, relative to the page */
static u16 inv_lut[29000];
static u8 glow_alpha[257];
static void init_fire(void)
{
    for (int i = 0; i < 29000; i++) {
        float v = 262144.0f / (i + .5f);
        inv_lut[i] = v > 65535 ? 65535 : (u16)v;
    }
    for (int f = 0; f <= 256; f++) {   /* pow(smoothstep(.12, 1, F), 1.6) * .75, in 0..7 */
        float F = f / 256.0f, t = clampf((F - .12f) / .88f, 0, 1), s = t * t * (3 - 2 * t);
        glow_alpha[f] = (u8)(powf(s, 1.6f) * .75f * 7 * 32);   /* x32: scaled by heat later */
    }
}
static inline float fract(float x) { return x - floorf(x); }
static inline float hash1(float n) { return fract(sinf(n) * 43758.5453f); }

static void render_fire(float uHeat)
{
    if (uHeat < .01f) { memset(fire_px, 0, sizeof fire_px); fire_dirty = 1; return; }
    float g = .6f + .5f * uHeat, H = 12 + 30 * uHeat, sp = .38f + .18f * uHeat, t = now_s * FIRE_SPEED;
    int bx[9], by[9], br2[9];
    for (int i = 0; i < 4; i++) {
        float cx = (i - 1.5f) * 4.6f * g + sinf(t * 2.1f + i) * 1.4f;
        float cy = 7 + (i & 1) * 4 + sinf(t * 2.7f + i * 1.7f) * 1.3f;
        float r = (6.2f - fabsf(i - 1.5f)) * g;
        bx[i] = (int)(cx * 16); by[i] = (int)(cy * 16); br2[i] = (int)(r * r * 256);
    }
    for (int i = 0; i < 5; i++) {
        float tt = t * sp + i / 5.0f, k = fract(tt), y = 8 + k * H;
        float cx = sinf(y * .1f - t * 1.3f + i * .3f) * 4.5f * g + (hash1(i + floorf(tt)) - .5f) * 6;
        float r = (6 + (2.2f - 6) * k) * g;
        bx[4 + i] = (int)(cx * 16); by[4 + i] = (int)(y * 16); br2[4 + i] = (int)(r * r * 256);
    }
    int hk = (int)(fminf_(1, uHeat * 2) * 256);
    for (int j = 0; j < FS; j++) {
        int py = (int)(((FS - 1 - j) + .5f) / FS * 64 * 16);
        for (int i = 0; i < FS; i++) {
            int px = (int)((((i + .5f) / FS) - .5f) * 56 * 16);
            u32 F = 0;
            for (int b = 0; b < 9; b++) {
                int dx = px - bx[b], dy = py - by[b];
                u32 d2 = (u32)(dx * dx + dy * dy) >> 6;
                if (d2 >= 29000) d2 = 28999;
                F += ((u32)br2[b] * inv_lut[d2]) >> 16;
            }
            u8 out;
            if (F > 333) {
                u32 F2 = 0;   /* offset copy for the inset highlight */
                int qx = px + 19, qy = py - 26;
                for (int b = 0; b < 9; b++) {
                    int dx = qx - bx[b], dy = qy - by[b];
                    u32 d2 = (u32)(dx * dx + dy * dy) >> 6;
                    if (d2 >= 29000) d2 = 28999;
                    F2 += ((u32)br2[b] * inv_lut[d2]) >> 16;
                }
                out = (F2 > 768 ? 0 : 1) | (7 << 5);
            } else if (F > 320) out = 1 | (7 << 5);
            else if (F > 256) out = 2 | (7 << 5);
            else {
                int a = (glow_alpha[F] * hk) >> 13;
                out = a > 0 ? (3 | (a << 5)) : 0;
            }
            fire_px[j * FS + i] = out;
        }
    }
    DC_FlushRange(fire_px, sizeof fire_px);
    fire_dirty = 1;
}

static void draw_fire_plane(void)
{
    glPushMatrix();
    glPolyFmt(POLY_ALPHA(30) | POLY_CULL_NONE | POLY_ID(39));
    GFX_TEX_FORMAT = fire_param; GFX_PAL_FORMAT = fire_pal;
    glColor(RGB15(31, 31, 31));
    glScalef32(inttof32(64), inttof32(64), inttof32(64));
    float x0 = 4 - 28, x1 = 4 + 28, y0 = 22, y1 = 86, z = -12;
    int T = inttot16(FS);
    glBegin(GL_QUADS);
    glTexCoord2t16(0, 0); glVertex3v16(floattov16(x0 / 64), floattov16(y1 / 64), floattov16(z / 64));
    glTexCoord2t16(0, T); glVertex3v16(floattov16(x0 / 64), floattov16(y0 / 64), floattov16(z / 64));
    glTexCoord2t16(T, T); glVertex3v16(floattov16(x1 / 64), floattov16(y0 / 64), floattov16(z / 64));
    glTexCoord2t16(T, 0); glVertex3v16(floattov16(x1 / 64), floattov16(y1 / 64), floattov16(z / 64));
    glPopMatrix(1);
}

/* ------------------------------------------------------------------ sound: a looping fire recording, plus generated clicks and whooshes for throws */
#define SR 16384
static s8 snd_crackle[512], snd_whoosh[SR * 35 / 100], snd_bed[SR];
static int sound_on = 1, bed_id = -1, paused = 0;
typedef struct { int frame; } Pending;
static int pending[16], npending;
static u32 rng_s = 0x1234567;
static inline int noise8(void) { rng_s = rng_s * 1664525 + 1013904223; return (int)(rng_s >> 24) - 128; }
static void init_sound(void)
{
    soundEnable();
    int prev = 0;
    for (int i = 0; i < (int)sizeof snd_crackle; i++) {   /* a crisp click: high-passed, fast decay */
        int n = noise8(), hp = n - prev; prev = n;
        float e = 1 - i / (float)sizeof snd_crackle; e = e * e * e;
        snd_crackle[i] = (s8)clampf(hp * .6f * e, -127, 127);
    }
    float y = 0;
    for (int i = 0; i < (int)sizeof snd_whoosh; i++) {
        y += (noise8() - y) * .18f;
        float e = 1 - i / (float)sizeof snd_whoosh; e = e * e * e;
        snd_whoosh[i] = (s8)clampf(y * 2.2f * e, -127, 127);
    }
    y = 0;
    for (int i = 0; i < SR; i++) { y += (noise8() - y) * .09f; snd_bed[i] = (s8)clampf(y * 2.5f, -127, 127); }
    DC_FlushRange(snd_crackle, sizeof snd_crackle);
    DC_FlushRange(snd_whoosh, sizeof snd_whoosh);
    DC_FlushRange(snd_bed, sizeof snd_bed);
}
static void play_crackle(void)
{
    if (!sound_on) return;
    soundPlaySample(snd_crackle, SoundFormat_8Bit, sizeof snd_crackle, SR + (rand() % (SR * 2)), 60 + rand() % 50, 32 + rand() % 64, false, 0);
}
static void crackle(int n)
{
    for (int i = 0; i < n; i++) {
        int delay = (int)(i * 40 * frand() / 16.7f);
        if (delay == 0) play_crackle();
        else if (npending < 16) pending[npending++] = vblanks + delay;
    }
}
static void whoosh(void)
{
    if (sound_on) soundPlaySample(snd_whoosh, SoundFormat_8Bit, sizeof snd_whoosh, SR, 70, 64, false, 0);
}
static void tick_sound(void)
{
    for (int i = 0; i < npending;) {
        if (vblanks >= pending[i]) { play_crackle(); pending[i] = pending[--npending]; }
        else i++;
    }
    if (sound_on && bed_id < 0) bed_id = soundPlaySample(fire_loop, SoundFormat_8Bit, sizeof fire_loop, FIRE_SR, 0, 64, true, 0);
    if (!sound_on && bed_id >= 0) { soundKill(bed_id); bed_id = -1; }
    if (bed_id >= 0) soundSetVolume(bed_id, (u8)(14 + shown * 100));   /* the recording swells with the fire */
}

/* ------------------------------------------------------------------ bottom screen: the toss tray */
static u16 *sub_bmp;
static u16 *icon_gfx[NUM_ITEM_TYPES];
#ifndef DEMO_SEL
#define DEMO_SEL 2
#endif
static int held = -1, sel = DEMO_SEL, drag_x, drag_y, down_x, down_y;
static int hist_x[8], hist_y[8], hist_f[8], hist_n;
static int item_of_tray(int k) { return k; }   /* tray spot k is items[k] */

static void init_tray(void)
{
    int bg = bgInitSub(3, BgType_Bmp16, BgSize_B16_256x256, 0, 0);
    sub_bmp = bgGetGfxPtr(bg);
    bgSetPriority(bg, 3);   /* the tray things draw over the picture */
    for (int y = 0; y < 192; y++) dmaCopy(bottom_bg + y * 256, sub_bmp + y * 256, 512);
    oamInit(&oamSub, SpriteMapping_1D_128, false);
    for (int t = 0; t < NUM_ITEM_TYPES; t++) {   /* 18 icons x 4 KB, in bank D */
        icon_gfx[t] = oamAllocateGfx(&oamSub, SpriteSize_64x64, SpriteColorFormat_256Color);
        dmaCopy(icon_tiles + t * 4096, icon_gfx[t], 4096);
    }
    dmaCopy(icon_pal, SPRITE_PALETTE_SUB, 512);
    REG_BLDCNT_SUB = BLEND_ALPHA | BLEND_DST_BG3;
    REG_BLDALPHA_SUB = 5 | (11 << 8);
}

static void draw_heat_bar(void)
{
    static int last = -1;
    int w = BAR_X1 - BAR_X0, fill = (int)(bar_shown * w + .5f);
    int flick = (vblanks >> 2) & 3;
    int tq = (int)(tint_t * 16 + .5f);   /* the bar takes the fire's colour */
    int key = (fill * 4 + flick) * 64 + tq;
    if (key == last) return;
    last = key;
    for (int y = BAR_Y0; y <= BAR_Y1; y++) {
        u16 *row = sub_bmp + y * 256;
        for (int x = 0; x < w; x++) {
            u16 c;
            if (x < fill) {   /* ember red -> amber -> cream along the bar (blue or purple during a fairy's boost) */
                float k = x / (float)w;
                float r0 = tint3(1, .15f, .6f), g0 = tint3(.35f, .45f, .2f), b0 = tint3(.08f, 1, 1);
                float r1 = tint3(1, .6f, 1), g1 = tint3(.9f, .9f, .7f), b1 = tint3(.63f, 1, 1);
                float r = r0 + (r1 - r0) * k, g = g0 + (g1 - g0) * k, b = b0 + (b1 - b0) * k * k;
                if (y == BAR_Y0 || ((x + flick) & 7) == 0) { r = fminf_(1, r + .08f); g = fminf_(1, g + .12f); b = fminf_(1, b + .1f); }
                c = col15(r, g, b);
            } else c = RGB15(4, 2, 5);
            row[BAR_X0 + x] = c | BIT(15);
        }
    }
}

/* the pause button: two bars while playing, a play triangle while paused */
static void draw_pause_button(void)
{
    static int last = -1;
    if (paused == last) return;
    last = paused;
    const u16 bg = RGB15(4, 2, 5) | BIT(15), ink = RGB15(31, 30, 26) | BIT(15), amber = RGB15(31, 22, 8) | BIT(15);
    int cx = (BTN_X0 + BTN_X1) / 2, cy = (BTN_Y0 + BTN_Y1) / 2;
    for (int y = BTN_Y0 + 3; y <= BTN_Y1 - 3; y++)
        for (int x = BTN_X0 + 3; x <= BTN_X1 - 3; x++) {
            int dy = y - cy, dx = x - cx;
            int on = paused ? (dx >= -3 && dx <= 4 && abs(dy) * 8 <= (4 - dx) * 5 + 2 && abs(dy) <= 5)
                            : (abs(dy) <= 5 && ((dx >= -4 && dx <= -2) || (dx >= 2 && dx <= 4)));
            sub_bmp[y * 256 + x] = on ? (paused ? amber : ink) : bg;
        }
}
static int in_button(int x, int y) { return x >= BTN_X0 - 4 && x <= BTN_X1 + 4 && y >= 0 && y <= BTN_Y1 + 4; }
/* paused: the fire holds its strength instead of dying down; everything else carries on */
static void set_paused(int p) { paused = p; }

static void update_tray_sprites(void)
{
    for (int k = 0; k < NUM_TRAY; k++) {
        Item *it = &items[item_of_tray(k)];
        int x = tray[k].x, y = tray[k].y;
        int avail = it->state == ST_REST;
        if (k == held) { x = drag_x; y = drag_y; }
        else if (k == sel && avail && held < 0) y -= 2 + ((vblanks >> 3) & 1) * 2;
        oamSet(&oamSub, k, x - 32, y - 32, 0, 0, SpriteSize_64x64, SpriteColorFormat_256Color,
               icon_gfx[tray[k].type], -1, false, it->locked, false, false, false);
        oamSub.oamMemory[k].blendMode = (avail || k == held) ? OBJMODE_NORMAL : OBJMODE_BLENDED;
    }
    oamUpdate(&oamSub);
}

static void unlock(int type)
{
    for (int i = 0; i < NUM_ITEMS; i++) {
        Item *it = &items[i];
        if (it->type != type || !it->locked) continue;
        it->locked = 0; it->state = ST_REST; it->scale = 1;
        crackle(3);
    }
}

static void toss(int k, float tx)
{
    Item *it = &items[item_of_tray(k)];
    if (it->state != ST_REST) return;
    if (it->hidden && it->type == IT_OCARINA) {   /* lifts off from where the mantel one sits */
        it->x = it->homex; it->y = it->homey; it->z = it->homez;
        it->rx = 0; it->ry = -14 * 3.14159265f / 180; it->rz = .08f; it->scale = 1;
    } else if (it->hidden) {   /* comes up from below the bottom of the picture */
        it->x = it->homex; it->y = -4; it->z = 62;
        it->rx = it->rz = 0; it->ry = (frand() - .5f) * .6f; it->scale = 1;
    }
    throw_at(it, tx);
}

static void handle_input(void)
{
    scanKeys();
    u32 down = keysDown(), hold = keysHeld(), up = keysUp();
    if (down & KEY_SELECT) sound_on = !sound_on;
    if (down & KEY_START) set_paused(!paused);
    if ((down & KEY_TOUCH)) {
        touchPosition t0; touchRead(&t0);
        if (in_button(t0.px, t0.py)) { set_paused(!paused); return; }
    }
    {   /* D-pad: move to the nearest thing in that direction */
        int dx = (down & KEY_RIGHT ? 1 : 0) - (down & KEY_LEFT ? 1 : 0), dy = (down & KEY_DOWN ? 1 : 0) - (down & KEY_UP ? 1 : 0);
        if (dx || dy) {
            int best = -1, bestd = 1 << 30;
            for (int k = 0; k < NUM_TRAY; k++) {
                int ox = tray[k].x - tray[sel].x, oy = tray[k].y - tray[sel].y;
                int along = ox * dx + oy * dy, across = dx ? abs(oy) : abs(ox);
                if (k == sel || along <= 0 || across > along || items[item_of_tray(k)].locked) continue;
                int d = along + across * 3;
                if (d < bestd) { bestd = d; best = k; }
            }
            if (best >= 0) sel = best;
        }
    }
    if (down & KEY_A) toss(sel, 4 + (frand() - .5f) * 24);

    touchPosition tp;
    if (hold & KEY_TOUCH) {
        touchRead(&tp);
        if (down & KEY_TOUCH) {
            held = -1;
            int best = 20 * 20;
            for (int k = 0; k < NUM_TRAY; k++) {
                if (items[item_of_tray(k)].state != ST_REST) continue;
                int dx = tp.px - tray[k].x, dy = tp.py - tray[k].y, d = dx * dx + dy * dy;
                if (d < best) { best = d; held = k; }
            }
            down_x = tp.px; down_y = tp.py; hist_n = 0;
            if (held >= 0) sel = held;
        }
        if (held >= 0) {
            if (items[item_of_tray(held)].state != ST_REST) held = -1;
            else {
                drag_x = tp.px; drag_y = tp.py;
                hist_x[hist_n & 7] = tp.px; hist_y[hist_n & 7] = tp.py; hist_f[hist_n & 7] = vblanks; hist_n++;
                if (tp.py < 6 && hist_n > 2) {   /* dragged off the top: straight into the room */
                    int o = (hist_n - 6) < 0 ? 0 : hist_n - 6;
                    float frames = fmaxf_(1, vblanks - hist_f[o & 7]);
                    float vx = (tp.px - hist_x[o & 7]) / frames * 60;
                    Item *it = &items[item_of_tray(held)];
                    toss(held, it->x + vx / 2.7f * .35f);
                    held = -1;
                }
            }
        }
    } else if ((up & KEY_TOUCH) && held >= 0) {
        int k = held; held = -1;
        int lx = drag_x, ly = drag_y;
        int moved = abs(lx - down_x) + abs(ly - down_y);
        Item *it = &items[item_of_tray(k)];
        if (moved < 8) { toss(k, 4 + (frand() - .5f) * 24); return; }
        int o = (hist_n - 6) < 0 ? 0 : hist_n - 6, l = (hist_n - 1) & 7;
        float frames = fmaxf_(1, hist_f[l] - hist_f[o & 7]);
        float vx = (hist_x[l] - hist_x[o & 7]) / frames * 60, vy = (hist_y[l] - hist_y[o & 7]) / frames * 60;
        if (vy < -110 || ly < 60) toss(k, it->x + vx / 2.7f * .35f);   /* flicked up: an arc toward where it was aimed */
        /* otherwise it just goes back on the ledge */
    }
}

/* ------------------------------------------------------------------ main */
static void setup_3d(void)
{
    glInit();
    glEnable(GL_TEXTURE_2D | GL_BLEND);
    glClearColor(1, 1, 5, 31);   /* night indigo #0d0b2a */
    glClearPolyID(63);
    glClearDepth(GL_MAX_DEPTH);
    glViewport(0, 0, 255, 191);
    glMaterialShinyness();
    GFX_SPECULAR_EMISSION = 0;
}

int main(void)
{
    {   /* DraStic can report a zero ARM9 heap end; use the retail value */
        extern char *fake_heap_start, *fake_heap_end;
        if (fake_heap_end <= fake_heap_start || (uintptr_t)fake_heap_end > 0x03000000) fake_heap_end = (char *)0x02380000;
    }
    videoSetMode(MODE_0_3D);
    videoSetModeSub(MODE_5_2D | DISPLAY_BG3_ACTIVE);
    vramSetBankC(VRAM_C_SUB_BG);
    vramSetBankD(VRAM_D_SUB_SPRITE);
    lcdMainOnTop();
    irqSet(IRQ_VBLANK, vblank);
    irqEnable(IRQ_VBLANK);

    upload_textures();
    build_static_lists();
    build_item_lists();
    init_items();
    init_mantel_ocarina();
#ifdef DEMO_FAIRY
    unlock(IT_FAIRY_BLUE);   /* test builds: start with the blue fairy earned */
#endif
    init_fire();
    init_sound();
    init_tray();
    setup_3d();
    srand(1234);

    int last_v = vblanks, frame = 0;
    float puff_clock = 0;
    last_feed = 0;
    while (pmMainLoop()) {
        int v = vblanks;
        float raw = fminf_(1, (v - last_v) / 60.0f), dt = fminf_(.05f, raw);
        if (raw <= 0) raw = dt = 1 / 60.0f;
        int last_seen_v = last_v;
        last_v = v;

        handle_input();
#ifdef DEMO_PAUSE
        { static int done; if (!done && v > 180) { done = 1; set_paused(1); } }
#endif
        draw_pause_button();
        now_s += raw;
        frame++;
#ifdef DEMO
        {   /* attract mode: toss the next thing on the ledge every couple of seconds */
            static float demo_t = 2;
            demo_t -= raw;
#ifdef DEMO_FAIRY
            if (demo_t <= 0 && loose.active && !loose.catching && loose.t > 3)   /* test builds: go for the loose fairy */
                for (int j = 0; j < NUM_TRAY; j++) if (items[j].type == IT_BOTTLE && items[j].state == ST_REST) { demo_t = 2.2f; sel = j; toss(j, 4); }
#endif
            if (demo_t <= 0) { demo_t = 2.2f; for (int k = 0; k < NUM_TRAY; k++) { int j = (sel + 1 + k) % NUM_TRAY; if (items[j].state == ST_REST) { sel = j; toss(j, 4 + (frand() - .5f) * 24); break; } } }
        }
#endif

        /* the fire holds for a while after each feed, then dies down */
        if (paused) last_feed = now_s;   /* held: no dying down while paused */
        else if (now_s - last_feed > HOLD) heat = fmaxf_(0, heat - DECAY * raw);
        if (boost_kind) {   /* a fairy's colour: the fire burns full while its bar drains (feeding fills it) */
            last_feed = now_s;
            if (!paused) heat -= (BOOST_START - BOOST_END) / (boost_kind == 2 ? BOOST_PURPLE : BOOST_BLUE) * raw;
            if (heat <= BOOST_END) { heat = BOOST_END; boost_kind = 0; }
        }
        /* a maxed red bar earns the blue fairy; a maxed blue bar, the purple one */
        if (heat >= UNLOCK && boost_kind < 2) unlock(boost_kind ? IT_FAIRY_PURPLE : IT_FAIRY_BLUE);
        bar_shown += (heat - bar_shown) * fminf_(1, raw * 3);
        shown += ((boost_kind ? 1 : heat) - shown) * fminf_(1, raw * 3);
        tint_t += ((float)boost_kind - tint_t) * fminf_(1, raw * 1.5f);
        blue_t = tint_t * .5f;   /* blue burns brighter, purple brighter still */
        fire_pal = fire_pal0 + (int)(tint_t * NSTEP + .5f) * 4;   /* palette base is in 16-byte steps */
        float fl = 1 + sinf(now_s * 13) * .05f + sinf(now_s * 29) * .04f + (frand() - .5f) * .05f;
        if (frand() < (.6f + 5 * shown) * dt) ember();
        puff_clock -= raw;
        if (puff_clock <= 0 && shown > .05f) { puff(); puff_clock = 1.7f - shown; }
        update_particles(dt);
        tick_items(raw);
        tick_wisp(dt);
        tick_loose(dt);
        tick_sound();

        fire_int = (.15f + 2.6f * shown) * fl * (1 + .7f * blue_t);   /* blue, then purple, burn brighter */
        hsl2rgb(.07f + shown * .03f, 1, .55f, fire_rgb);
        {   /* blue fire lights the room blue */
            float to[3] = { tint3(fire_rgb[0], .18f, .7f), tint3(fire_rgb[1], .36f, .18f), tint3(fire_rgb[2], 1, 1) };
            for (int k = 0; k < 3; k++) fire_rgb[k] = to[k];
        }
        amb_int = .22f + .3f * shown + .18f * blue_t;
        mantel_int = (.35f + .9f * shown * fl) * (1 + .5f * blue_t);
        float glow_min = .12f + .05f * sinf(now_s * 2);
        relight_static(fmaxf_(glow_min, shown * .55f * fl), (.1f + .9f * fminf_(1, shown * 1.6f)) * (.92f + .08f * fl));
        {   /* redraw the flame every frame; if frames start running long, every other one */
            static int slow;
            slow = (v - last_seen_v > 1) ? (slow < 8 ? slow + 1 : 8) : (slow > 0 ? slow - 1 : 0);
            if (slow < 4 || (frame & 1)) render_fire(shown * (.96f + .04f * fl));
        }

        glMatrixMode(GL_PROJECTION);
        glLoadIdentity();
        gluPerspective(40, 256.0f / 192.0f, 4, 640);
        glMatrixMode(GL_MODELVIEW);
        glLoadIdentity();
        gluLookAt(CAM_X, CAM_Y, CAM_Z, LOOK_X, LOOK_Y, LOOK_Z, 0, 1, 0);

        draw_static();
        draw_item(&mantel_ocarina, 0);
        for (int i = 0; i < NUM_ITEMS; i++) draw_item(&items[i], 0);
        draw_fire_plane();
        for (int i = 0; i < NUM_ITEMS; i++) draw_item(&items[i], 1);
        draw_particles();
        draw_wisp();
        glFlush(GL_TRANS_MANUALSORT | GL_WBUFFERING);

        draw_heat_bar();
        update_tray_sprites();
        threadWaitForVBlank();
    }
    return 0;
}
