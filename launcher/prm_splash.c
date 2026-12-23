/* PRM 启动动画播放器（6.9.5 节日特别版）
 *
 * 编译进 PyInstaller 的 Windows 启动器。双击 exe 后，在解压任何文件之前就建立一个
 * 分层窗口并开始播放；解压、Python 初始化、WebView2 建窗口都在同时进行。
 *   - 视频：MPEG-1（pl_mpeg 软件解码，不依赖系统解码器），放在 exe 的资源里，不写磁盘
 *   - 帧 0~149 装配动画，150~170 只有风扇在转的循环（启动超过 5 秒时使用）
 *   - 节日：按本机日期选择。圣诞用专门的画面，其余节日用色度矩阵改配色 + 飘落物 + 祝福语
 *   - 子进程用环境变量 PRM_SPLASH_HWND 找到本窗口，用 WM_APP+1 汇报阶段，WM_APP+2 表示界面就绪
 *   - 显示：优先用显卡通道（prm_gpu.h），提前排好约 0.4 秒的画面；不可用时改用分层窗口
 * 动画只是装饰：任何一步失败都直接返回，不影响程序启动。
 */
#ifdef _WIN32
#ifndef PRM_TEST
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#endif
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "zlib.h"
#define PL_MPEG_IMPLEMENTATION
#define PLM_NO_STDIO
#include "pl_mpeg.h"
#include "prm_splash.h"

#define BW 960
#define BH 540
#define FPS 30.0
#define F_MAIN 150
#define F_HOLD 21
#define WM_PRM_STAGE (WM_APP + 1)   /* wParam = 阶段，lParam = 进度千分比 */
#define WM_PRM_READY (WM_APP + 2)
#define WM_PRM_CLOSE (WM_APP + 3)
#define MAX_SECONDS 90.0
#define STRIP_Y 450                  /* 这一行以下（文字和进度条）按屏幕分辨率绘制 */

typedef struct { char name[12]; uint16_t w, h; float x, y; uint32_t off; } SPR;
typedef struct { const char *id; int video; float m[4]; uint32_t c1, c2; int fx; const char *greet; } THEME;
enum { FX_DUST, FX_SNOW, FX_FIREWORK, FX_LANTERN, FX_LEAF, FX_STAR, FX_MOON, FX_HEART, FX_CONFETTI, FX_HALLOWEEN };
#define ID4 { 1, 0, 0, 1 }
#define M_RED { -0.75f, 0.87f, 1.55f, 0.04f }
static const THEME THEMES[] = {
    { "daily",     0, ID4, 0x40C4FF, 0xA85CFF, FX_DUST, NULL },
    { "xmas",      1, ID4, 0xFFC45C, 0xFF5440, FX_SNOW, "g_xmas" },
    { "spring",    0, M_RED, 0xFFC45C, 0xFF4030, FX_FIREWORK, "g_spring" },
    { "lantern",   0, M_RED, 0xFFC45C, 0xFF6A30, FX_LANTERN, "g_lantern" },
    { "dragon",    0, { -0.28f, 1.04f, -0.88f, -0.39f }, 0xC8F07A, 0x3CC87A, FX_LEAF, "g_dragon" },
    { "qixi",      0, { 1.15f, -0.70f, 0.57f, 1.03f }, 0xD48CFF, 0x5C8CFF, FX_STAR, "g_qixi" },
    { "moon",      0, { 0.86f, 1.44f, -0.29f, -0.62f }, 0xFFE08C, 0x6C9CFF, FX_MOON, "g_moon" },
    { "newyear",   0, M_RED, 0xFFD070, 0xFF5A3C, FX_CONFETTI, "g_newyear" },
    { "valentine", 0, { 0.08f, -0.03f, 1.58f, -0.21f }, 0xFFA0C0, 0xFF4C8C, FX_HEART, "g_valentine" },
    { "labour",    0, M_RED, 0xFFD070, 0xFF5A3C, FX_CONFETTI, "g_labour" },
    { "national",  0, M_RED, 0xFFD050, 0xFF3828, FX_FIREWORK, "g_national" },
    { "halloween", 0, { 0.62f, 1.65f, 0.83f, -0.93f }, 0xFFA040, 0xB050FF, FX_HALLOWEEN, "g_halloween" },
};
#define NTHEME ((int)(sizeof(THEMES) / sizeof(THEMES[0])))
/* 农历节日的公历日期：春节、元宵、端午、七夕、中秋（2026~2050） */
static const int LUNAR[][5] = {
#include "lunar.inc"
};

static struct {
    HWND volatile hwnd; HANDLE thread, up;
    volatile LONG stage, prog;         /* 阶段、千分比 */
    volatile LONG ready, abort_;
    int demo, nogpu; const THEME *th;
} G;

/* ------------------------------------------------------------ 日期 → 主题 */
static int daynum(int y, int m, int d) {   /* 儒略日 */
    int a = (14 - m) / 12; y = y + 4800 - a; m = m + 12 * a - 3;
    return d + (153 * m + 2) / 5 + 365 * y + y / 4 - y / 100 + y / 400 - 32045;
}
static int dn8(int v) { return daynum(v / 10000, v / 100 % 100, v % 100); }
static const char *theme_for(int y, int m, int d) {
    int t = daynum(y, m, d), md = m * 100 + d, i;
    for (i = 0; i < (int)(sizeof(LUNAR) / sizeof(LUNAR[0])); i++) {
        const int *r = LUNAR[i];
        if (r[0] / 10000 != y) continue;
        if (t >= dn8(r[0]) - 1 && t <= dn8(r[0]) + 6) return "spring";      /* 除夕 ~ 初七 */
        if (t >= dn8(r[1]) - 2 && t <= dn8(r[1]) + 1) return "lantern";     /* 正月十三 ~ 十六 */
        if (abs(t - dn8(r[2])) <= 1) return "dragon";
        if (t == dn8(r[3])) return "qixi";
        if (abs(t - dn8(r[4])) <= 1) return "moon";
    }
    if (md == 101) return "newyear";
    if (md == 214) return "valentine";
    if (md >= 501 && md <= 505) return "labour";
    if (md >= 1001 && md <= 1007) return "national";
    if (md == 1031) return "halloween";
    if (md >= 1220 && md <= 1226) return "xmas";
    return "daily";
}
static const THEME *theme_id(const char *id) {
    int i; for (i = 0; i < NTHEME; i++) if (!strcmp(THEMES[i].id, id)) return &THEMES[i];
    return NULL;
}

/* ------------------------------------------------------------ 画布 */
typedef struct {
    int W, H, y0; float s; uint32_t *px;                /* 预乘 BGRA */
    uint32_t base[BW * BH];                          /* 960x540 视频帧 */
    int *xi; uint8_t *xf; uint8_t *mask;
    uint8_t *raw; SPR *spr; int nspr; const uint8_t *blob;
} CV;
static const SPR *find(CV *c, const char *n) {
    int i; for (i = 0; i < c->nspr; i++) if (!strncmp(c->spr[i].name, n, 12)) return &c->spr[i];
    return NULL;
}
static inline int cl8(int v) { return v < 0 ? 0 : v > 255 ? 255 : v; }

static void to_base(CV *c, const uint8_t *Y, const uint8_t *Cb, const uint8_t *Cr, int yw, int cw, const float *m) {
    int x, y, m0 = (int)(m[0] * 256), m1 = (int)(m[1] * 256), m2 = (int)(m[2] * 256), m3 = (int)(m[3] * 256);
    for (y = 0; y < BH; y += 2) {
        const uint8_t *y0 = Y + y * yw, *y1 = y0 + yw, *pb = Cb + (y >> 1) * cw, *pr = Cr + (y >> 1) * cw;
        uint32_t *d0 = c->base + y * BW, *d1 = d0 + BW;
        for (x = 0; x < BW; x += 2) {
            int b0 = pb[x >> 1] - 128, r0 = pr[x >> 1] - 128;
            int cb = (m0 * b0 + m1 * r0) >> 8, cr = (m2 * b0 + m3 * r0) >> 8;
            int R = 409 * cr + 128, Gc = -100 * cb - 208 * cr + 128, B = 516 * cb + 128, k;
            for (k = 0; k < 4; k++) {
                int l = 298 * ((k < 2 ? y0 : y1)[x + (k & 1)] - 16);
                uint32_t v = 0xFF000000u | (uint32_t)cl8((l + R) >> 8) << 16 | (uint32_t)cl8((l + Gc) >> 8) << 8 | (uint32_t)cl8((l + B) >> 8);
                (k < 2 ? d0 : d1)[x + (k & 1)] = v;
            }
        }
    }
}
static inline uint32_t lerp32(uint32_t a, uint32_t b, uint32_t f) {      /* f: 0~256 */
    uint32_t rb = (((a & 0xFF00FF) * (256 - f) + (b & 0xFF00FF) * f) >> 8) & 0xFF00FF;
    uint32_t ag = (((a >> 8) & 0xFF00FF) * (256 - f) + ((b >> 8) & 0xFF00FF) * f) & 0xFF00FF00;
    return rb | ag;
}
static void upscale(CV *c, const uint32_t *src) {
    int x, y; float inv = 1.0f / c->s;
    if (c->W == BW && c->H == BH) { memcpy(c->px + c->y0 * BW, src + c->y0 * BW, (size_t)(BH - c->y0) * BW * 4); return; }
    for (y = c->y0; y < c->H; y++) {
        float fy = (y + .5f) * inv - .5f; int iy = (int)floorf(fy); uint32_t wy; const uint32_t *a, *b; uint32_t *d = c->px + y * c->W;
        wy = (uint32_t)((fy - iy) * 256); if (iy < 0) { iy = 0; wy = 0; } if (iy > BH - 2) { iy = BH - 2; wy = 256; }
        a = src + iy * BW; b = a + BW;
        for (x = 0; x < c->W; x++) {
            int i = c->xi[x]; uint32_t f = c->xf[x];
            d[x] = lerp32(lerp32(a[i], a[i + 1], f), lerp32(b[i], b[i + 1], f), wy);
        }
    }
}
/* 画精灵：中心 (cx,cy) 与宽度 w 用 960x540 坐标，ang 旋转，sx 横向压缩（翻转效果），alpha 0~1，tint 0xRRGGBB */
static void blit(CV *c, const SPR *s, float cx, float cy, float w, float ang, float sx, float alpha, uint32_t tint, int add) {
    float k, co = cosf(ang), si = sinf(ang), hw, hh, ex, ey; int x, y, x0, x1, y0, y1; const uint32_t *t;
    int tr = tint >> 16 & 255, tg = tint >> 8 & 255, tb = tint & 255, al = (int)(alpha * 256);
    if (!s || al <= 2) return;
    if (al > 256) al = 256;
    if (fabsf(sx) < .08f) sx = .08f;
    k = w * c->s / s->w; cx *= c->s; cy *= c->s; hw = s->w * k * fabsf(sx) / 2; hh = s->h * k / 2;
    ex = fabsf(hw * co) + fabsf(hh * si) + 1; ey = fabsf(hw * si) + fabsf(hh * co) + 1;
    x0 = (int)(cx - ex); x1 = (int)(cx + ex) + 1; y0 = (int)(cy - ey); y1 = (int)(cy + ey) + 1;
    if (x0 < 0) x0 = 0;
    if (y0 < c->y0) y0 = c->y0;
    if (x1 > c->W) x1 = c->W;
    if (y1 > c->H) y1 = c->H;
    t = (const uint32_t *)(c->blob + s->off);
    for (y = y0; y < y1; y++) for (x = x0; x < x1; x++) {
        float dx = x + .5f - cx, dy = y + .5f - cy;
        float u = (dx * co + dy * si) / (k * sx) + s->w * .5f - .5f, v = (-dx * si + dy * co) / k + s->h * .5f - .5f;
        int iu = (int)floorf(u), iv = (int)floorf(v), a, r, g, b, ia; uint32_t p, *d, q[4]; int j;
        if (iu < -1 || iv < -1 || iu >= s->w || iv >= s->h) continue;
        for (j = 0; j < 4; j++) { int xx = iu + (j & 1), yy = iv + (j >> 1); q[j] = (xx < 0 || yy < 0 || xx >= s->w || yy >= s->h) ? 0 : t[yy * s->w + xx]; }
        p = lerp32(lerp32(q[0], q[1], (uint32_t)((u - iu) * 256)), lerp32(q[2], q[3], (uint32_t)((u - iu) * 256)), (uint32_t)((v - iv) * 256));
        if (!p) continue;
        a = (int)(p >> 24) * al >> 8; r = (int)(p >> 16 & 255) * al * tr / (255 * 256); g = (int)(p >> 8 & 255) * al * tg / (255 * 256); b = (int)(p & 255) * al * tb / (255 * 256);
        d = c->px + y * c->W + x; ia = add ? 256 : 256 - a - (a >> 7);
        *d = 0xFF000000u | (uint32_t)cl8(((int)(*d >> 16 & 255) * ia >> 8) + r) << 16 | (uint32_t)cl8(((int)(*d >> 8 & 255) * ia >> 8) + g) << 8 | (uint32_t)cl8(((int)(*d & 255) * ia >> 8) + b);
    }
}
static void label(CV *c, const char *n, float alpha, float dy) {
    const SPR *s = find(c, n); if (s) blit(c, s, s->x + s->w / 4.0f, s->y + s->h / 4.0f + dy, s->w / 2.0f, 0, 1, alpha, 0xFFFFFF, 0);
}
static float rnd(uint32_t i) { i = (i ^ 61) ^ (i >> 16); i *= 9; i ^= i >> 4; i *= 0x27d4eb2d; i ^= i >> 15; return (i & 0xFFFFFF) / 16777216.0f; }
static float sst(float u) { u = u < 0 ? 0 : u > 1 ? 1 : u; return u * u * (3 - 2 * u); }

static void firework(CV *c, const SPR *dot, float x, float y, float t, uint32_t col, uint32_t seed) {
    int i, j; float life = 1.5f;
    if (t < 0 || t > life) return;
    for (i = 0; i < 46; i++) {
        float a = 6.2832f * i / 46 + rnd(seed + i) * .12f, v = (i % 2 ? 128.f : 84.f) * (.88f + .24f * rnd(seed + i * 7)), e = 1 - expf(-2.6f * t), f = 1 - t / life;
        for (j = 0; j < 4; j++) {
            float tt = t - j * .028f, ee; if (tt < 0) break; ee = 1 - expf(-2.6f * tt); (void)e;
            blit(c, dot, x + cosf(a) * v * ee, y + sinf(a) * v * ee + 26 * tt * tt, 13.f - j * 2.2f, 0, 1, f * (1 - j * .22f), i % 2 ? col : 0xFFF0C0, 1);
        }
    }
}
static void effects(CV *c, int fx, float t) {
    const SPR *dot = find(c, "dot"), *s; int i;
    static const uint32_t FW[4] = { 0xFFC850, 0xFF6048, 0xFFE8A0, 0xFF9040 };
    if (fx != FX_SNOW) for (i = 0; i < 120; i++) {                       /* 微尘 */
        float a = rnd(i) * 6.2832f + t * .09f, r = 225 + rnd(i + 500) * 450, z = sinf(a), x = 480 + cosf(a) * r, y = 248 + (rnd(i + 900) - .5f) * 495 + z * r * .18f;
        blit(c, dot, x, y, 3.f + 4 * rnd(i + 77), 0, 1, (.55f + .45f * z) * (.55f + .3f * sinf(t * 3 + r)), fx == FX_DUST ? 0xAFC8FF : 0xFFE6BE, 1);
    }
    switch (fx) {
    case FX_SNOW: s = find(c, "snow"); for (i = 0; i < 190; i++) {
        float z = rnd(i + 11), sp = 22 + z * 74, y = fmodf(rnd(i) * 600 + t * sp, 600) - 30, x = rnd(i + 300) * 980 - 10 + sinf(t * 1.1f + i) * (4 + 11 * z);
        blit(c, s, x, y, z < .8f ? 3.2f + z * 7 : 9 + (z - .8f) * 62, 0, 1, z < .8f ? .5f + .5f * z : .5f, 0xFFFFFF, 0); } break;
    case FX_FIREWORK: for (i = 0; i < 14; i++) {
        float per = 7.f, t0 = .25f + i * .5f, tt = fmodf(t - t0 + 70, per); if (t < t0) continue;
        firework(c, dot, (i % 2 ? 700 + 200 * rnd(i + 5) : 60 + 220 * rnd(i + 5)), 70 + 170 * rnd(i + 40), tt, FW[i % 4], i * 131); } break;
    case FX_LANTERN: s = find(c, "lantern"); for (i = 0; i < 17; i++) {
        float z = rnd(i + 3), y = 620 - fmodf(rnd(i + 60) * 700 + t * (24 + 34 * z), 700), x = (i % 2 ? 660 : 10) + rnd(i + 90) * 290 + sinf(t * .8f + i) * 9;
        blit(c, s, x, y, 15 + 26 * z, sinf(t * .9f + i) * .07f, 1, .45f + .5f * z, 0xFFFFFF, 0); } break;
    case FX_LEAF: s = find(c, "leaf"); for (i = 0; i < 26; i++) {
        float z = rnd(i + 3), y = fmodf(rnd(i + 60) * 620 + t * (34 + 46 * z), 620) - 40, x = rnd(i + 90) * 960 + sinf(t * 1.2f + i) * 24;
        blit(c, s, x, y, 13 + 19 * z, i + t * (.6f + z) * (i % 2 ? 1 : -1), cosf(t * 1.6f + i) * .35f + .65f, .5f + .45f * z, 0xFFFFFF, 0); } break;
    case FX_MOON: blit(c, find(c, "moon"), 838, 112, 170, 0, 1, .96f * sst((t - .15f) / .8f), 0xFFFFFF, 0); /* fall through */
    case FX_STAR: s = find(c, "star"); for (i = 0; i < 34; i++) {
        float k = sinf(t * (1.2f + 1.6f * rnd(i)) + i * 1.7f), x = rnd(i + 20) * 960, y = rnd(i + 70) * 400; if (k <= 0 || (fx == FX_MOON && x > 740 && y < 210)) continue;
        blit(c, s, x, y, 7 + 15 * rnd(i + 33), 0, 1, k * .9f, fx == FX_STAR && i % 3 == 0 ? 0xE2C0FF : 0xFFFFFF, 1); }
        if (fx == FX_STAR) for (i = 0; i < 3; i++) { float tt = fmodf(t + 4 - i * 1.3f, 4.f), j; if (tt > .8f) continue;
            for (j = 0; j < 14; j++) blit(c, dot, 230 + i * 260 + (tt * 330 - j * 7), 40 + i * 24 + (tt * 330 - j * 7) * .42f, 8 - j * .5f, 0, 1, (1 - j / 14) * sinf(tt / .8f * 3.14f), 0xE8D8FF, 1); }
        break;
    case FX_HEART: s = find(c, "heart"); for (i = 0; i < 24; i++) {
        float z = rnd(i + 3), y = 600 - fmodf(rnd(i + 60) * 660 + t * (32 + 44 * z), 660), x = rnd(i + 90) * 960 + sinf(t * 1.3f + i) * 14;
        blit(c, s, x, y, 9 + 18 * z, sinf(t + i) * .25f, 1, .4f + .5f * z, 0xFFFFFF, 0); } break;
    case FX_CONFETTI: { static const uint32_t C[5] = { 0xFFD060, 0xFF5C48, 0xFFF2D0, 0xFF9A3C, 0x7CD8FF }; s = find(c, "conf"); for (i = 0; i < 70; i++) {
        float z = rnd(i + 3), y = fmodf(rnd(i + 60) * 600 + t * (52 + 70 * z), 600) - 30, x = rnd(i + 90) * 960 + sinf(t * 1.5f + i) * 16;
        blit(c, s, x, y, 5 + 6 * z, i + t * (1 + 2 * z), cosf(t * (3 + 2 * z) + i), .55f + .4f * z, C[i % 5], 0); } } break;
    case FX_HALLOWEEN: s = find(c, "bat"); for (i = 0; i < 11; i++) {
        float z = rnd(i + 3), x = fmodf(rnd(i + 60) * 1100 + t * (56 + 60 * z), 1100) - 70, y = 40 + rnd(i + 90) * 330 + sinf(t * 2 + i) * 18;
        blit(c, s, i % 2 ? x : 960 - x, y, 24 + 26 * z, sinf(t * 2 + i) * .12f, .78f + .22f * sinf(t * 13 + i), .95f, 0xFFFFFF, 0); }
        s = find(c, "pump"); for (i = 0; i < 9; i++) { float z = rnd(i + 13), y = fmodf(rnd(i + 160) * 640 + t * (30 + 30 * z), 640) - 50;
        blit(c, s, rnd(i + 190) * 960, y, 15 + 17 * z, sinf(t + i) * .3f, 1, .92f, 0xFFFFFF, 0); } break;
    default: break;
    }
}
static void bar(CV *c, float p, uint32_t a, uint32_t b) {
    int h = (int)(3.75f * c->s + .5f), g = (int)(22 * c->s), x, y, n = (int)(c->W * p);
    for (y = c->H - h - g; y < c->H; y++) {
        uint32_t *d = c->px + y * c->W; int in = y >= c->H - h; float q = in ? 1 : 1 - (float)(c->H - h - y) / g; int gl = (int)(q * q * q * 92);
        for (x = 0; x < c->W; x++) {
            uint32_t col = lerp32(a, b, (uint32_t)(x * 256 / c->W)); int k = in ? 256 : gl;
            if (x >= n) { float e = 1 - (x - n) / (18 * c->s); if (e < 0) e = 0; if (in) { int w = 22; uint32_t v = d[x]; if (e > 0) v = lerp32(v, col, (uint32_t)(e * e * 150)); d[x] = 0xFF000000u | (lerp32(v, 0xFFFFFF, w) & 0xFFFFFF); continue; } k = (int)(gl * e * e); }
            if (k) d[x] = 0xFF000000u | (lerp32(d[x], col, k) & 0xFFFFFF);
        }
    }
}
static int cv_init(CV *c, float s, const void *z, size_t zn) {
    uLongf rn; int x, y; float r, inv = 1 / s;
    c->s = s; c->W = (int)(BW * s + .5f) & ~1; c->H = (int)(BH * s + .5f) & ~1;
    memcpy(&x, z, 4); rn = x; c->raw = malloc(rn); if (!c->raw) return 0;
    { z_stream q; int e; memset(&q, 0, sizeof(q)); if (inflateInit(&q) != Z_OK) return 0; q.next_in = (Bytef *)z + 4; q.avail_in = (uInt)(zn - 4); q.next_out = c->raw; q.avail_out = (uInt)rn; e = inflate(&q, Z_FINISH); inflateEnd(&q); if (e != Z_STREAM_END) return 0; }
    c->nspr = *(int *)c->raw; c->spr = (SPR *)(c->raw + 8); c->blob = c->raw + 8 + c->nspr * sizeof(SPR);
    c->xi = malloc(c->W * sizeof(int)); c->xf = malloc(c->W); c->mask = malloc(c->W * c->H);
    if (!c->xi || !c->xf || !c->mask) return 0;
    for (x = 0; x < c->W; x++) { float f = (x + .5f) * inv - .5f; int i = (int)floorf(f), w; w = (int)((f - i) * 256); if (i < 0) { i = 0; w = 0; } if (i > BW - 2) { i = BW - 2; w = 255; } c->xi[x] = i; c->xf[x] = (uint8_t)w; }
    r = 16 * s;                                       /* 圆角 + 抗锯齿 */
    for (y = 0; y < c->H; y++) for (x = 0; x < c->W; x++) {
        float dx = fmaxf(r - (x + .5f), (x + .5f) - (c->W - r)), dy = fmaxf(r - (y + .5f), (y + .5f) - (c->H - r)), a = 1;
        if (dx > 0 && dy > 0) a = r - sqrtf(dx * dx + dy * dy) + .5f;
        c->mask[y * c->W + x] = (uint8_t)(a <= 0 ? 0 : a >= 1 ? 255 : a * 255);
    }
    return 1;
}
static void cv_free(CV *c) { free(c->raw); free(c->xi); free(c->xf); free(c->mask); }
static void corners(CV *c) {
    int x, y, r = (int)(17 * c->s), k;
    for (y = 0; y < c->H; y++) { if (y == r) y = c->H - r; for (k = 0; k < 2 * r; k++) { x = k < r ? k : c->W - 2 * r + k;
        { uint32_t *d = c->px + y * c->W + x; int m = c->mask[y * c->W + x]; if (m < 255) *d = (uint32_t)m << 24 | (uint32_t)((*d >> 16 & 255) * m / 255) << 16 | (uint32_t)((*d >> 8 & 255) * m / 255) << 8 | (uint32_t)((*d & 255) * m / 255); } } }
}

/* ------------------------------------------------------------ 视频 */
typedef struct { plm_t *p; int cur; uint8_t *hold; int nh, yw, cw, ch; } VID;
static int vid_open(VID *v, const void *d, size_t n) {
    memset(v, 0, sizeof(*v)); v->cur = -1; v->p = plm_create_with_memory((uint8_t *)d, n, FALSE); if (!v->p) return 0;
    plm_set_audio_enabled(v->p, FALSE); return plm_get_width(v->p) == BW && plm_get_height(v->p) == BH;
}
#define HSZ(v) ((size_t)(v)->yw * BH + (size_t)(v)->cw * (BH / 2) * 2)
static int vid_step(VID *v, CV *c, int want, const float *m) {       /* 解码到 want 帧并转换；返回是否有新画面 */
    plm_frame_t *f = NULL;
    if (want < F_MAIN) {
        while (v->cur < want) { plm_frame_t *q = plm_decode_video(v->p); if (!q) return 0; f = q; v->cur++; }
        if (!f) return 0;
        to_base(c, f->y.data, f->cb.data, f->cr.data, f->y.width, f->cb.width, m); return 1;
    }
    { int h = (want - F_MAIN) % F_HOLD; uint8_t *b;
      while (v->nh <= h) {
          f = plm_decode_video(v->p); if (!f) return 0; v->cur++;
          if (v->cur < F_MAIN) continue;
          if (!v->hold) { v->yw = f->y.width; v->cw = f->cb.width; v->hold = malloc(HSZ(v) * F_HOLD); if (!v->hold) return 0; }
          b = v->hold + HSZ(v) * v->nh++; memcpy(b, f->y.data, (size_t)v->yw * BH); b += (size_t)v->yw * BH;
          memcpy(b, f->cb.data, (size_t)v->cw * (BH / 2)); memcpy(b + (size_t)v->cw * (BH / 2), f->cr.data, (size_t)v->cw * (BH / 2));
      }
      b = v->hold + HSZ(v) * h; to_base(c, b, b + (size_t)v->yw * BH, b + (size_t)v->yw * BH + (size_t)v->cw * (BH / 2), v->yw, v->cw, m); return 1; }
}
static void vid_close(VID *v) { if (v->p) plm_destroy(v->p); free(v->hold); }

/* 画一整帧 */
static void overlay(CV *c, const THEME *th, float t, float prog, int stage, float st_age) {
    float in = sst((t - .1f) / .4f); char nm[8]; int v = (int)(prog * 100 + .5f), i; float x = 919.5f; char num[8];
    bar(c, prog, th->c1, th->c2);
    label(c, "title", in, 0); if (th->greet) label(c, th->greet, sst((t - .35f) / .4f), 0);
    snprintf(nm, sizeof(nm), "s%d", stage); label(c, nm, in * sst(st_age / .22f), 4 * (1 - sst(st_age / .22f)));
    snprintf(num, sizeof(num), "%d%%", v > 100 ? 100 : v);
    for (i = (int)strlen(num) - 1; i >= 0; i--) { const SPR *s; char n[3] = { 'd', num[i], 0 }; s = find(c, n); if (!s) break; x -= s->w / 2.f; blit(c, s, x + s->w / 4.f, 473.f, s->w / 2.f, 0, 1, in, 0xFFFFFF, 0); }
}
static void compose(CV *c, const THEME *th, float t, float prog, int stage, float st_age) {
    upscale(c, c->base); effects(c, th->fx, t); overlay(c, th, t, prog, stage, st_age); corners(c);
}
/* 显卡通道：lo 为 960x540 画面（视频 + 飘落物），hi 只画底部一条高清文字；放大和圆角交给显卡 */
static void compose_gpu(CV *c, CV *lo, uint32_t *base, uint32_t *strip, const THEME *th, float t, float prog, int stage, float st_age) {
    memcpy(base, c->base, sizeof(c->base)); lo->px = base; effects(lo, th->fx, t);
    c->px = strip - (ptrdiff_t)c->y0 * c->W; upscale(c, base); overlay(c, th, t, prog, stage, st_age);
}

#ifndef PRM_TEST
#include "prm_gpu.h"
/* ------------------------------------------------------------ 窗口线程 */
static const void *res(const char *n, size_t *len) {
    HRSRC r = FindResourceA(NULL, n, (LPCSTR)MAKEINTRESOURCEA(10)); HGLOBAL g = r ? LoadResource(NULL, r) : NULL;
    *len = r ? SizeofResource(NULL, r) : 0; return g ? LockResource(g) : NULL;
}
static LRESULT CALLBACK wproc(HWND h, UINT m, WPARAM w, LPARAM l) {
    switch (m) {
    case WM_PRM_STAGE: if ((LONG)w >= G.stage && w <= 5) { G.stage = (LONG)w; if (l > G.prog) G.prog = l > 960 ? 960 : (LONG)l; } return 0;
    case WM_PRM_READY: AllowSetForegroundWindow(ASFW_ANY); InterlockedExchange(&G.ready, 1); return 0;
    case WM_PRM_CLOSE: case WM_LBUTTONUP: case WM_CLOSE: InterlockedExchange(&G.abort_, 1); return 0;   /* 单击动画可跳过 */
    case WM_MOUSEACTIVATE: return MA_NOACTIVATE;
    }
    return DefWindowProcW(h, m, w, l);
}
static double now(void) { static LARGE_INTEGER f; LARGE_INTEGER c; if (!f.QuadPart) QueryPerformanceFrequency(&f); QueryPerformanceCounter(&c); return (double)c.QuadPart / f.QuadPart; }

/* 两个线程：合成线程提前算好若干帧放进环形缓冲，显示线程负责送到屏幕。
 * 显卡通道下，显示线程把现成的帧排进系统的显示队列；分层窗口方式下，按 30 帧/秒对齐屏幕刷新贴出去。 */
#define RING 8
#define PREROLL 3
typedef struct { HBITMAP bmp; uint32_t *px, *strip; float fade; int last; } SLOT;
static struct { CV *c; VID v; SLOT s[RING]; HANDLE fill, empty; volatile LONG quit; volatile LONG made; int maxms; double summs; int gpu; CV *lo; GPU g; } P;
static void boost(void);

static DWORD WINAPI produce(LPVOID arg) {
    const THEME *th = G.th; double t, vt = 0, tstage = 0, tready = -1, tend = -1, dt = 1 / FPS; float prog = 0; int stage = 0, k; (void)arg;
    boost();
    for (k = 0;; k++) {
        SLOT *s = &P.s[k % RING]; float tgt, fade; int st; double c0;
        WaitForSingleObject(P.empty, INFINITE); if (P.quit) return 0;
        c0 = now(); t = k * dt;
        if (G.demo) {                                       /* 预览：模拟 5 秒加载 */
            float q = (float)(t / 5.0); G.stage = q < .08f ? 0 : q < .38f ? 1 : q < .5f ? 2 : q < .62f ? 3 : q < .78f ? 4 : 5; G.prog = (LONG)(q * 960); if (t > 5.0) G.ready = 1;
        }
        if (G.ready && tready < 0) tready = t;
        if (tready >= 0 && tend < 0 && t - tready > .25 && t > 1.0) tend = t;
        if (t > MAX_SECONDS && tend < 0) tend = t;
        st = tready >= 0 ? 6 : G.stage; if (st != stage) { stage = st; tstage = t; }
        tgt = 1; if (tready < 0) { tgt = G.prog / 1000.0f + .05f * (1 - expf(-(float)(t - tstage) / 2.5f)); if (tgt > .97f) tgt = .97f; }
        if (tgt > prog) prog += (tgt - prog) * (1 - expf(-(float)dt * (tready >= 0 ? 12.f : 5.f)));
        if (tready >= 0 && t - tready > .2) prog = 1;
        vid_step(&P.v, P.c, (int)(vt * FPS + .01), th->m);
        if (P.gpu) compose_gpu(P.c, P.lo, s->px, s->strip, th, (float)t, prog, stage, (float)(t - tstage));
        else { P.c->px = s->px; compose(P.c, th, (float)t, prog, stage, (float)(t - tstage)); }
        vt += dt * (tready >= 0 && vt * FPS < F_MAIN - 3 ? 2 : 1);                 /* 就绪后两倍速走完装配 */
        fade = sst((float)(t + dt) / .22f); if (tend >= 0) fade *= 1 - sst((float)(t - tend) / .3f);
        s->fade = fade; s->last = tend >= 0 && t - tend >= .3;
        { double ms = (now() - c0) * 1000; P.summs += ms; if (ms > P.maxms) P.maxms = (int)(ms + .5); }
        InterlockedIncrement(&P.made); ReleaseSemaphore(P.fill, 1, NULL);
        if (s->last) return 0;
    }
}
/* 提高线程优先级：登记为播放类线程，并关闭系统对本进程的节能降速 */
static void boost(void) {
    HMODULE a = sysdll(L"avrt.dll"); HANDLE (WINAPI *f)(LPCWSTR, LPDWORD) = a ? (void *)GetProcAddress(a, "AvSetMmThreadCharacteristicsW") : NULL; DWORD ix = 0;
    if (!f || !f(L"Playback", &ix)) SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
}
static void no_throttle(void) {
    struct { ULONG v, ctl, st; } q = { 1, 1, 0 };
    BOOL (WINAPI *f)(HANDLE, int, LPVOID, DWORD) = (void *)GetProcAddress(GetModuleHandleW(L"kernel32.dll"), "SetProcessInformation");
    if (f) f(GetCurrentProcess(), 4, &q, sizeof(q));
}
static int appfile(wchar_t *p, const wchar_t *n) {
    int k = GetEnvironmentVariableW(L"APPDATA", p, MAX_PATH - 60); if (!k || k >= MAX_PATH - 60) return 0;
    wcscat(p, L"\\ResourceMonitor"); CreateDirectoryW(p, NULL); wcscat(p, n); return 1;
}
/* 显卡驱动异常导致上次播放时崩溃的话，标记文件会留下来，这次就改用分层窗口方式 */
static int gpu_guard(int begin) {
    wchar_t p[MAX_PATH]; HANDLE f; int old; if (!appfile(p, L"\\splash_gpu.lock")) return 1;
    old = GetFileAttributesW(p) != INVALID_FILE_ATTRIBUTES; if (!begin || old) { DeleteFileW(p); return !old; }
    f = CreateFileW(p, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL); if (f != INVALID_HANDLE_VALUE) CloseHandle(f);
    return 1;
}
static void perf_log(const char *id, int w, int h, int n, double span, int late, double maxgap, int under, double first) {
    wchar_t p[MAX_PATH]; char b[500], x[120] = ""; DWORD o; HANDLE f; SYSTEMTIME st; int k;
    if (!appfile(p, L"\\splash_perf.log")) return;
    f = CreateFileW(p, FILE_APPEND_DATA, FILE_SHARE_READ, NULL, OPEN_ALWAYS, 0, NULL); if (f == INVALID_HANDLE_VALUE) return;
    if (GetFileSize(f, NULL) > 65536) { CloseHandle(f); f = CreateFileW(p, FILE_APPEND_DATA, FILE_SHARE_READ, NULL, CREATE_ALWAYS, 0, NULL); if (f == INVALID_HANDLE_VALUE) return; }
    GetLocalTime(&st);
    if (P.gpu) {
        if (P.g.stats) snprintf(x, sizeof(x), " hz=%.2f screen_late=%d missed_vblanks=%d min_queue=%d", P.g.hz, P.g.hits, P.g.miss, P.g.mindepth);
        else snprintf(x, sizeof(x), " hz=%.2f screen_late=na", P.g.hz);
    }
    k = snprintf(b, sizeof(b), "%04d-%02d-%02d %02d:%02d:%02d mode=%s theme=%s size=%dx%d frames=%d fps=%.2f%s late=%d max_gap_ms=%.1f underrun=%d compose_avg_ms=%.1f compose_max_ms=%d first_frame_ms=%.0f%s\r\n",
        st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond, P.gpu ? "gpu" : "layered", id, w, h, n, span > 0 ? (n - 1) / span : 0, x, late, maxgap * 1000, under,
        P.made ? P.summs / P.made : 0, P.maxms, first * 1000, G.demo ? " demo" : "");
    WriteFile(f, b, (DWORD)k, &o, NULL); CloseHandle(f);
}
static double refresh_rate(HMONITOR m) {
    MONITORINFOEXW mi; DEVMODEW dm; mi.cbSize = sizeof(mi); memset(&dm, 0, sizeof(dm)); dm.dmSize = sizeof(dm);
    if (GetMonitorInfoW(m, (MONITORINFO *)&mi) && EnumDisplaySettingsW(mi.szDevice, ENUM_CURRENT_SETTINGS, &dm) && dm.dmDisplayFrequency >= 24) return dm.dmDisplayFrequency == 59 ? 60 : dm.dmDisplayFrequency;
    return 60;
}
static void pump(void) { MSG msg; while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) DispatchMessageW(&msg); }

static DWORD WINAPI run(LPVOID arg) {
    const THEME *th = G.th; size_t vn, sn; const void *vd = res(th->video ? "PRM_XMAS" : "PRM_DAILY", &vn), *sd = res("PRM_SPRITES", &sn);
    CV *c = P.c = calloc(1, sizeof(CV)); HDC scr = NULL, dc = NULL; HWND h = NULL; WNDCLASSW wc; BITMAPINFO bi; MONITORINFO mi; HMONITOR mon; POINT pt, org = { 0, 0 }; SIZE sz; HANDLE pt_ = NULL; HGDIOBJ old = NULL;
    double t00 = now(), next, prev = 0, start = 0, maxgap = 0, first = 0, hz = 60; float s = 1; int dpi, aw, ah, i, n = 0, late = 0, under = 0, guard = 0;
    HMODULE u32 = GetModuleHandleW(L"user32.dll"), dwm = NULL, mm = NULL; HRESULT (WINAPI *flush)(void) = NULL; UINT (WINAPI *tb)(UINT) = NULL, (WINAPI *te)(UINT) = NULL; (void)arg;
    if (!c || !vd || !sd) goto done;
    { typedef HANDLE (WINAPI *F1)(HANDLE); F1 f = (F1)(void *)GetProcAddress(u32, "SetThreadDpiAwarenessContext"); if (f) f((HANDLE)(LONG_PTR)-2); }  /* 系统 DPI：高分屏上文字清晰 */
    if ((dwm = sysdll(L"dwmapi.dll"))) flush = (void *)GetProcAddress(dwm, "DwmFlush");
    if ((mm = sysdll(L"winmm.dll"))) { tb = (void *)GetProcAddress(mm, "timeBeginPeriod"); te = (void *)GetProcAddress(mm, "timeEndPeriod"); }
    if (tb) tb(1);
    no_throttle(); boost();
    scr = GetDC(NULL); dpi = GetDeviceCaps(scr, LOGPIXELSX);
    pt.x = pt.y = 0; mi.cbSize = sizeof(mi); mon = MonitorFromPoint(pt, MONITOR_DEFAULTTOPRIMARY); if (!GetMonitorInfoW(mon, &mi)) goto done;
    hz = refresh_rate(mon);
    aw = mi.rcWork.right - mi.rcWork.left; ah = mi.rcWork.bottom - mi.rcWork.top;
    s = dpi / 96.0f; if (s > 1.6f) s = 1.6f; if (s < 1) s = 1;
    if (s * BW > aw * .8f) s = aw * .8f / BW;
    if (s * BH > ah * .8f) s = ah * .8f / BH;
    if (!cv_init(c, s, sd, sn) || !vid_open(&P.v, vd, vn)) goto done;
    memset(&wc, 0, sizeof(wc)); wc.lpfnWndProc = wproc; wc.hInstance = GetModuleHandleW(NULL); wc.lpszClassName = L"PRMSplashWindow"; wc.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_APPSTARTING); RegisterClassW(&wc);
    pt.x = mi.rcWork.left + (aw - c->W) / 2; pt.y = mi.rcWork.top + (ah - c->H) / 2; sz.cx = c->W; sz.cy = c->H;
#define MKWIN(ex) CreateWindowExW((ex) | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, wc.lpszClassName, L"PRM Splash", WS_POPUP, pt.x, pt.y, c->W, c->H, NULL, NULL, wc.hInstance, NULL)
    if (!G.nogpu && gpu_guard(1)) {                                           /* 显卡通道 */
        guard = 1; c->y0 = (int)(STRIP_Y * s);
        if (gpu_device(&P.g, c->W, c->H, c->y0) && (h = MKWIN(0x00200000)) && gpu_attach(&P.g, h, hz) && (P.lo = malloc(sizeof(CV)))) {
            memcpy(P.lo, c, sizeof(CV)); P.lo->W = BW; P.lo->H = BH; P.lo->s = 1; P.lo->y0 = 0; P.gpu = 1;
        } else { gpu_close(&P.g); if (h) DestroyWindow(h); h = NULL; c->y0 = 0; }
    }
    if (P.gpu) for (i = 0; i < RING; i++) { P.s[i].px = malloc(BW * BH * 4); P.s[i].strip = malloc((size_t)c->W * (c->H - c->y0) * 4); if (!P.s[i].px || !P.s[i].strip) goto done; }
    else {
        memset(&bi, 0, sizeof(bi)); bi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER); bi.bmiHeader.biWidth = c->W; bi.bmiHeader.biHeight = -c->H; bi.bmiHeader.biPlanes = 1; bi.bmiHeader.biBitCount = 32;
        dc = CreateCompatibleDC(scr); if (!dc) goto done;
        for (i = 0; i < RING; i++) { P.s[i].bmp = CreateDIBSection(dc, &bi, DIB_RGB_COLORS, (void **)&P.s[i].px, NULL, 0); if (!P.s[i].bmp) goto done; }
        h = MKWIN(WS_EX_LAYERED); if (!h) goto done;
    }
    P.fill = CreateSemaphoreW(NULL, 0, RING, NULL); P.empty = CreateSemaphoreW(NULL, RING, RING, NULL); if (!P.fill || !P.empty) goto done;
    G.hwnd = h;
    pt_ = CreateThread(NULL, 0, produce, NULL, 0, NULL); if (!pt_) goto done;
    { double lim = now() + .25; while (P.made < PREROLL && now() < lim) Sleep(1); }
    next = now();
    for (;; n++) {
        SLOT *q = &P.s[n % RING]; double w, t; int bad = 0;
        if (WaitForSingleObject(P.fill, 0) != WAIT_OBJECT_0) {               /* 缓冲空了：等下一帧，不跳帧 */
            if (n && (!P.gpu || P.g.acc / hz - (now() - start) < 1 / FPS)) under++;      /* 显卡通道：队列也快放完了才算 */
            if (WaitForSingleObject(P.fill, 5000) != WAIT_OBJECT_0) break;
        }
        pump(); if (G.abort_) break;
        if (P.gpu) {                                                          /* 队列排满时 Present 会等待，节奏由屏幕刷新决定 */
            int k = (int)((n + 1) * hz / FPS + .5) - (int)(n * hz / FPS + .5);
            while (n && !G.abort_ && now() - start < P.g.acc / hz - (double)GQ / FPS) { Sleep(2); pump(); }   /* 窗口被遮住或远程桌面时 Present 不会等待，按时间限速 */
            bad = !gpu_frame(&P.g, q->px, q->strip, 16 * c->s, q->fade, k < 1 ? 1 : k);
        } else {
            for (;;) {                                                        /* 等到这一帧的时间，期间处理消息 */
                pump(); w = next - now() - .010; if (w <= 0) break;
                MsgWaitForMultipleObjects(0, NULL, FALSE, (DWORD)(w * 1000) + 1, QS_ALLINPUT);
            }
            while (now() < next - .0045) { if (!flush || flush() != S_OK) Sleep(1); }   /* 落在离目标时间最近的一次屏幕刷新上 */
            { BLENDFUNCTION bf = { AC_SRC_OVER, 0, 255, AC_SRC_ALPHA }; HGDIOBJ o; bf.SourceConstantAlpha = (BYTE)(255 * q->fade); o = SelectObject(dc, q->bmp); if (!old) old = o; UpdateLayeredWindow(h, scr, &pt, &sz, dc, &org, 0, &bf, ULW_ALPHA); SelectObject(dc, old); }
        }
        if (bad) break;                                                       /* 显卡设备丢失：收起动画，不影响启动 */
        t = now(); if (!n) { ShowWindow(h, SW_SHOWNOACTIVATE); start = t; first = t - t00; next = t; SetEvent(G.up); }
        else { double g = t - prev; if (g > maxgap) maxgap = g; if (g > 1.5 / FPS) late++; }
        prev = t; next += 1 / FPS; if (t > next) next = t + .5 / FPS;
        if (q->last) { n++; break; }
        ReleaseSemaphore(P.empty, 1, NULL);
    }
    if (P.gpu && !G.abort_) { double lim = now() + (GQ + 1) / FPS; while (now() < lim && !G.abort_) { pump(); gpu_stats(&P.g); Sleep(8); } }   /* 等队列里的画面放完 */
    ShowWindow(h, SW_HIDE); perf_log(th->id, c->W, c->H, n, prev - start, late, maxgap, under, first);
done:
    G.hwnd = NULL; SetEvent(G.up);
    if (pt_) { P.quit = 1; ReleaseSemaphore(P.empty, 1, NULL); WaitForSingleObject(pt_, 3000); CloseHandle(pt_); }
    gpu_close(&P.g);
    if (h) DestroyWindow(h);
    if (guard) gpu_guard(0);
    for (i = 0; i < RING; i++) { if (P.s[i].bmp) DeleteObject(P.s[i].bmp); else if (P.gpu) { free(P.s[i].px); free(P.s[i].strip); } }
    if (dc) DeleteDC(dc);
    if (scr) ReleaseDC(NULL, scr);
    if (P.fill) CloseHandle(P.fill);
    if (P.empty) CloseHandle(P.empty);
    if (te && tb) te(1);
    vid_close(&P.v); free(P.lo); if (c) { cv_free(c); free(c); }
    return 0;
}
int prm_splash_boot(void) {
    int argc = 0, i, off = 0; LPWSTR *av; char id[24] = ""; SYSTEMTIME st; wchar_t e[24];
    if (GetEnvironmentVariableW(L"_PYI_PARENT_PROCESS_LEVEL", e, 24) && !GetEnvironmentVariableW(L"PYINSTALLER_RESET_ENVIRONMENT", e, 24)) return 0;      /* 子进程：不再播放 */
    SetEnvironmentVariableW(L"PRM_SPLASH_HWND", NULL);
    av = CommandLineToArgvW(GetCommandLineW(), &argc);
    for (i = 1; av && i < argc; i++) {
        const wchar_t *a = av[i];
        if (!wcscmp(a, L"--ec-helper") || !wcscmp(a, L"--apply-update") || !wcscmp(a, L"--serve") || !wcscmp(a, L"--no-splash") || !wcsncmp(a, L"--multiprocessing", 17)) off = 1;
        if (!wcscmp(a, L"--splash-gdi")) G.nogpu = 1;                          /* 不用显卡通道，排查问题用 */
        if (!wcsncmp(a, L"--splash=", 9)) snprintf(id, sizeof(id), "%ls", a + 9);
        if (!wcsncmp(a, L"--splash-demo", 13)) { G.demo = 1; if (a[13] == L'=') snprintf(id, sizeof(id), "%ls", a + 14); }
    }
    if (av) LocalFree(av);
    if (off) return 0;
    GetLocalTime(&st); G.th = id[0] ? theme_id(id) : NULL; if (!G.th) G.th = theme_id(theme_for(st.wYear, st.wMonth, st.wDay));
    G.up = CreateEventW(NULL, TRUE, FALSE, NULL); G.thread = CreateThread(NULL, 0, run, NULL, 0, NULL); if (!G.thread) return G.demo;
    if (G.demo) { WaitForSingleObject(G.thread, INFINITE); return 1; }
    AllowSetForegroundWindow(ASFW_ANY);                                       /* 让主界面出现时能到最前面 */
    WaitForSingleObject(G.up, 350);                                           /* 先让动画露面，再开始解压 */
    return 0;
}
/* 启动子进程之前调用：把窗口句柄告诉它 */
static void share_hwnd(void) {
    wchar_t e[24]; if (!G.thread) return;
    WaitForSingleObject(G.up, 1500);
    if (G.hwnd) { swprintf(e, 24, L"%llu", (unsigned long long)(ULONG_PTR)G.hwnd); SetEnvironmentVariableW(L"PRM_SPLASH_HWND", e); }
}
void prm_splash_progress(int stage, float v) { if (!G.thread) return; if (stage == 2) share_hwnd(); G.prog = (LONG)(v * 1000); G.stage = stage; }
void prm_splash_close(void) {
    HWND h = G.hwnd; wchar_t e[24];
    if (!h && GetEnvironmentVariableW(L"PRM_SPLASH_HWND", e, 24)) h = (HWND)(ULONG_PTR)_wcstoui64(e, NULL, 10);   /* 子进程报错时也要收起父进程的动画 */
    if (h) PostMessageW(h, WM_PRM_CLOSE, 0, 0); if (G.thread) { WaitForSingleObject(G.thread, 700); } }
#endif
#endif
