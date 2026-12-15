#!/usr/bin/env python3
"""Loaf Achieved: a flour-dusted robot's first sourdough.

Stdlib-only soft rasterizer: shapes are scanline-filled polygons on a
2x supersampled canvas, then box-downsampled and encoded as PNG with
zlib/struct. Deterministic output, 1024x1024.
"""
import math
import os
import random
import struct
import zlib

SS = 2                 # supersampling factor
SIZE = 1024
W = SIZE * SS
H = SIZE * SS


def C(hexstr):
    return (int(hexstr[0:2], 16), int(hexstr[2:4], 16), int(hexstr[4:6], 16))


# ---- palette -------------------------------------------------------------
CREAM_HI = C("fbeed3")
CREAM_LO = C("f0cf9f")
FLOOR = C("c98d5a")
FLOOR_D = C("b37744")
WOOD = C("a06a3c")
WOOD_D = C("7d5027")
WOOD_L = C("c08a4e")
TEAL = C("2fa8a0")
TEAL_D = C("1f7a76")
TEAL_L = C("63c9bd")
FACE = C("22303e")
FACE_L = C("33475c")
GLOW = C("aef3e8")
PINK = C("f7a8b8")
APRON = C("fdf3df")
APRON_SH = C("ecd9b8")
TERRA = C("d96f4e")
TERRA_D = C("b95536")
CRUST = C("c97e35")
CRUST_D = C("9e5a20")
CRUST_L = C("e8a854")
CRUMB = C("f6dfae")
FLOUR = C("ffffff")
SACK = C("e6d3ae")
SACK_D = C("c9ad7d")
WHEAT = C("d9a441")


class Canvas:
    def __init__(self):
        self.buf = bytearray(W * H * 3)

    def gradient(self, top, bottom, y0=0, y1=SIZE):
        for y in range(int(y0 * SS), min(H, int(y1 * SS))):
            t = (y / SS - y0) / max(1.0, (y1 - y0))
            r = int(top[0] + (bottom[0] - top[0]) * t)
            g = int(top[1] + (bottom[1] - top[1]) * t)
            b = int(top[2] + (bottom[2] - top[2]) * t)
            row = bytes((r, g, b)) * W
            self.buf[y * W * 3:(y + 1) * W * 3] = row

    def fill_poly(self, pts, color, alpha=1.0):
        """Scanline polygon fill; pts in 1024-space."""
        p = [(x * SS, y * SS) for x, y in pts]
        ys = [q[1] for q in p]
        y_lo = max(0, int(math.floor(min(ys))))
        y_hi = min(H - 1, int(math.ceil(max(ys))))
        n = len(p)
        cr, cg, cb = color
        ia = 1.0 - alpha
        buf = self.buf
        for y in range(y_lo, y_hi + 1):
            yc = y + 0.5
            nodes = []
            for i in range(n):
                x1, y1 = p[i]
                x2, y2 = p[(i + 1) % n]
                if (y1 <= yc < y2) or (y2 <= yc < y1):
                    nodes.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
            if len(nodes) < 2:
                continue
            nodes.sort()
            base = y * W * 3
            for k in range(0, len(nodes) - 1, 2):
                xa = max(0, int(math.ceil(nodes[k] - 0.5)))
                xb = min(W - 1, int(math.floor(nodes[k + 1] - 0.5)))
                if xb < xa:
                    continue
                if alpha >= 0.999:
                    seg = bytes((cr, cg, cb)) * (xb - xa + 1)
                    buf[base + xa * 3:base + (xb + 1) * 3] = seg
                else:
                    for x in range(xa, xb + 1):
                        i = base + x * 3
                        buf[i] = int(cr * alpha + buf[i] * ia)
                        buf[i + 1] = int(cg * alpha + buf[i + 1] * ia)
                        buf[i + 2] = int(cb * alpha + buf[i + 2] * ia)


# ---- shape point builders (1024-space) -----------------------------------

def rot(pt, cx, cy, deg):
    a = math.radians(deg)
    dx, dy = pt[0] - cx, pt[1] - cy
    return (cx + dx * math.cos(a) - dy * math.sin(a),
            cy + dx * math.sin(a) + dy * math.cos(a))


def ellipse_pts(cx, cy, rx, ry, deg=0.0, n=72):
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        pts.append(rot((cx + rx * math.cos(a), cy + ry * math.sin(a)), cx, cy, deg))
    return pts


def circle_pts(cx, cy, r, n=48):
    return ellipse_pts(cx, cy, r, r, 0.0, n)


def rrect_pts(cx, cy, w, h, r, deg=0.0):
    pts = []
    for ccx, ccy, start in ((cx + w / 2 - r, cy - h / 2 + r, -90),
                            (cx + w / 2 - r, cy + h / 2 - r, 0),
                            (cx - w / 2 + r, cy + h / 2 - r, 90),
                            (cx - w / 2 + r, cy - h / 2 + r, 180)):
        for i in range(9):
            a = math.radians(start + 90 * i / 8)
            pts.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
    if deg:
        pts = [rot(p, cx, cy, deg) for p in pts]
    return pts


def capsule_pts(x1, y1, x2, y2, w):
    r = w / 2.0
    ang = math.atan2(y2 - y1, x2 - x1)
    pts = []
    for i in range(13):                      # cap around end point
        a = ang - math.pi / 2 + math.pi * i / 12
        pts.append((x2 + r * math.cos(a), y2 + r * math.sin(a)))
    for i in range(13):                      # cap around start point
        a = ang + math.pi / 2 + math.pi * i / 12
        pts.append((x1 + r * math.cos(a), y1 + r * math.sin(a)))
    return pts


def arc_pts(cx, cy, rx, ry, a0, a1, n=40):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n)))
            for i in range(n + 1)]


# ---- drawing helpers ------------------------------------------------------

def ell(cv, cx, cy, rx, ry, color, alpha=1.0, deg=0.0):
    cv.fill_poly(ellipse_pts(cx, cy, rx, ry, deg), color, alpha)


def circ(cv, cx, cy, r, color, alpha=1.0):
    cv.fill_poly(circle_pts(cx, cy, r), color, alpha)


def soft(cv, cx, cy, rx, ry, color, alpha=0.5, deg=0.0, layers=5):
    """Layered translucent ellipses -> soft shading / flour puffs."""
    for i in range(layers, 0, -1):
        t = i / layers
        ell(cv, cx, cy, rx * (0.45 + 0.55 * t), ry * (0.45 + 0.55 * t),
            color, alpha / layers * 1.6, deg)


def line(cv, x1, y1, x2, y2, w, color, alpha=1.0):
    cv.fill_poly(capsule_pts(x1, y1, x2, y2, w), color, alpha)


def polyline(cv, pts, w, color, alpha=1.0):
    for i in range(len(pts) - 1):
        line(cv, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], w, color, alpha)
    for x, y in pts[::max(1, len(pts) // 6)]:
        circ(cv, x, y, w / 2.0, color, alpha)


def dashed(cv, pts, w, color, dash=14.0, gap=10.0, alpha=1.0):
    for i in range(len(pts) - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        seg = math.hypot(x2 - x1, y2 - y1)
        if seg == 0:
            continue
        d = 0.0
        while d < seg:
            e = min(seg, d + dash)
            line(cv, x1 + (x2 - x1) * d / seg, y1 + (y2 - y1) * d / seg,
                 x1 + (x2 - x1) * e / seg, y1 + (y2 - y1) * e / seg, w, color, alpha)
            d += dash + gap


def flour_blob(cv, cx, cy, r, rng, alpha=0.92):
    """Irregular clump of flour: overlapping white discs."""
    for _ in range(7):
        circ(cv, cx + rng.uniform(-r, r) * 0.7, cy + rng.uniform(-r, r) * 0.55,
             r * rng.uniform(0.35, 0.62), FLOUR, alpha)
    circ(cv, cx, cy, r * 0.55, FLOUR, alpha)


def dust(cv, cx, cy, rx, ry, n, rng, alpha=0.85):
    """Broken flour dusting: many small irregular specks, no solid blob."""
    for _ in range(n):
        a = rng.uniform(0, 2 * math.pi)
        d = math.sqrt(rng.random())
        ell(cv, cx + rx * d * math.cos(a), cy + ry * d * math.sin(a),
            rng.uniform(5.0, 13.0), rng.uniform(3.0, 8.0),
            FLOUR, alpha * rng.uniform(0.4, 0.85), rng.uniform(-35, 35))


def jar(cv, cx, base_y, w, h, body, lid):
    cv.fill_poly(rrect_pts(cx, base_y - h / 2, w, h, 12), body)
    ell(cv, cx - w * 0.22, base_y - h * 0.62, w * 0.13, h * 0.3, FLOUR, 0.35)
    cv.fill_poly(rrect_pts(cx, base_y - h - 7, w * 0.82, 16, 7), lid)


def wheat_stalk(cv, x, y, scale, deg, color=WHEAT, alpha=1.0):
    """Simple wheat icon: stem plus paired grains."""
    top = rot((x, y - 95 * scale), x, y, deg)
    line(cv, x, y, top[0], top[1], 6 * scale, color, alpha)
    for i in range(5):
        t = 0.35 + 0.15 * i
        bx = x + (top[0] - x) * t
        by = y + (top[1] - y) * t
        for side in (-1, 1):
            gx, gy = rot((bx + side * 16 * scale, by - 15 * scale), bx, by, deg)
            ell(cv, gx, gy, 6.5 * scale, 15 * scale, color, alpha,
                deg + side * 38)


# ---- scene ----------------------------------------------------------------

def draw(cv):
    rng = random.Random(20261215)

    # warm kitchen wall + floor
    cv.gradient(CREAM_HI, CREAM_LO, 0, 848)
    cv.gradient(FLOOR, FLOOR_D, 848, SIZE)
    for i in range(6):                       # floor planks
        y = 872 + i * 30
        line(cv, 0, y, SIZE, y, 3, FLOOR_D, 0.45)
    cv.fill_poly(rrect_pts(512, 846, SIZE, 16, 2), WOOD_L)   # baseboard
    soft(cv, 512, 470, 400, 400, C("fff6e0"), 0.55)          # halo behind robot
    soft(cv, 512, 905, 300, 42, C("8a5a30"), 0.5)            # ground shadow
    ell(cv, 512, 908, 262, 33, C("7c4c24"), 0.3)            # firm contact ellipse

    # shelves kept clear of the robot silhouette
    for sx, sy in ((150, 330),):
        cv.fill_poly(rrect_pts(sx, sy, 270, 18, 8), WOOD)
        cv.fill_poly(rrect_pts(sx, sy + 12, 270, 8, 4), WOOD_D)
    jar(cv, 78, 321, 62, 96, C("e8b04b"), TERRA)
    jar(cv, 152, 321, 54, 76, C("b7d3c8"), WOOD)
    jar(cv, 222, 321, 58, 88, FLOUR, TERRA_D)
    # hanging utensils, far left
    line(cv, 52, 430, 52, 520, 9, WOOD_D)
    ell(cv, 52, 545, 20, 30, WOOD_L)
    line(cv, 104, 430, 104, 505, 9, WOOD_D)
    circ(cv, 104, 528, 24, C("c8ccd2"))

    # flour sack, lower left, with wheat icon and heaped flour mouth
    cv.fill_poly([(96, 700), (252, 700), (272, 884), (76, 884)], SACK)
    soft(cv, 130, 800, 42, 95, SACK_D, 0.5)
    ell(cv, 174, 700, 82, 26, SACK_D)
    ell(cv, 174, 692, 70, 30, FLOUR)                     # flour heaped in mouth
    ell(cv, 150, 678, 38, 20, FLOUR)
    wheat_stalk(cv, 174, 848, 0.95, 0, TERRA_D)
    dashed(cv, [(92, 726), (256, 726)], 4, SACK_D, 12, 9, 0.8)

    # small flour pile on the floor, right, with speckles (not a cloud)
    ell(cv, 852, 926, 92, 20, FLOUR, 0.92)
    ell(cv, 836, 914, 46, 15, FLOUR, 0.92)
    for _ in range(70):
        circ(cv, 852 + rng.uniform(-120, 120), 918 + rng.uniform(-16, 26),
             rng.uniform(2.5, 5.5), FLOUR, 0.85)

    # ---- robot arms (behind body, routed outside the silhouette) ----
    for pts, inward in ((((352, 640), (258, 472), (462, 268)), 20),
                        (((672, 640), (772, 492), (682, 312)), -20)):
        # dark inner shadow separates arm from head/body silhouette
        polyline(cv, [(x + inward, y + 6) for x, y in pts], 68, C("124f4b"), 0.55)
        polyline(cv, list(pts), 66, TEAL_D)
        polyline(cv, [(x, y - 8) for x, y in pts], 52, TEAL)
        polyline(cv, [(x - inward * 0.7, y - 16) for x, y in pts], 14, TEAL_L, 0.55)
        ex, ey = pts[1]                                   # mechanical elbow
        circ(cv, ex, ey, 36, C("124f4b"))
        circ(cv, ex, ey, 30, TEAL_D)
        circ(cv, ex, ey, 19, TEAL)
        circ(cv, ex, ey, 9, C("ffd166"))
        for bx, by in ((-21, -21), (21, -21), (-21, 21), (21, 21)):
            circ(cv, ex + bx * 0.82, ey + by * 0.82, 4, C("124f4b"))

    # feet
    ell(cv, 420, 892, 72, 30, TEAL_D)
    ell(cv, 604, 892, 72, 30, TEAL_D)
    ell(cv, 420, 882, 66, 24, TEAL)
    ell(cv, 604, 882, 66, 24, TEAL)

    # body
    ell(cv, 512, 700, 192, 196, TEAL)
    soft(cv, 640, 730, 105, 165, TEAL_D, 0.55)           # side shading
    soft(cv, 405, 590, 80, 110, TEAL_L, 0.5)             # key light
    circ(cv, 512, 548, 17, C("ffd166"))                  # chest light
    circ(cv, 512, 548, 9, C("fff3c4"))

    # ---- apron (reads as cloth) ----
    apron = [(428, 566), (596, 566), (652, 856), (372, 856)]
    cv.fill_poly(apron, APRON)
    soft(cv, 610, 720, 55, 140, APRON_SH, 0.6)
    line(cv, 452, 540, 436, 580, 18, TERRA)              # shoulder straps
    line(cv, 572, 540, 588, 580, 18, TERRA)
    line(cv, 442, 574, 512, 648, 16, TERRA)              # neck strap V on chest
    line(cv, 582, 574, 512, 648, 16, TERRA)
    circ(cv, 512, 648, 11, TERRA_D)
    cv.fill_poly([(404, 694), (620, 694), (628, 728), (396, 728)], TERRA)  # waistband
    # waist tie knot + bow on the right side
    ell(cv, 666, 692, 32, 14, TERRA, 1.0, -32)            # upper loop
    ell(cv, 664, 692, 18, 7, TERRA_D, 0.65, -32)
    ell(cv, 670, 724, 30, 13, TERRA, 1.0, 26)             # lower loop
    ell(cv, 668, 724, 16, 6, TERRA_D, 0.65, 26)
    cv.fill_poly([(646, 722), (664, 728), (688, 800), (664, 806), (650, 758)], TERRA)   # long tail
    cv.fill_poly([(632, 724), (648, 726), (646, 786), (624, 780)], TERRA_D)             # short tail
    cv.fill_poly(rrect_pts(640, 712, 30, 30, 9), TERRA_D)  # knot block
    # contrasting pocket + dashed stitching
    cv.fill_poly(rrect_pts(512, 800, 128, 86, 14), C("f6c177"))
    dashed(cv, [(458, 766), (566, 766), (566, 832), (458, 832), (458, 766)],
           4.5, TERRA_D, 11, 8, 0.9)
    dashed(cv, [(392, 838), (632, 838)], 5, TERRA_D, 13, 9, 0.9)   # hem stitching
    dashed(cv, [(438, 584), (586, 584)], 4.5, TERRA_D, 11, 8, 0.8)
    # soft flour dusting on the apron top: translucent veils, no clumps
    soft(cv, 458, 618, 46, 22, FLOUR, 0.5)
    soft(cv, 572, 630, 38, 18, FLOUR, 0.45)
    soft(cv, 512, 600, 70, 14, FLOUR, 0.35)
    dust(cv, 470, 640, 30, 16, 8, rng, 0.4)
    dust(cv, 560, 656, 24, 13, 6, rng, 0.35)

    # ---- head (no antenna: it competed with the raised left hand) ----
    ell(cv, 512, 402, 208, 178, TEAL)
    soft(cv, 652, 440, 95, 140, TEAL_D, 0.5)
    soft(cv, 392, 300, 95, 80, TEAL_L, 0.55)
    # ear caps
    circ(cv, 306, 420, 34, TEAL_D)
    circ(cv, 718, 420, 34, TEAL_D)
    circ(cv, 306, 420, 18, C("ffd166"))
    circ(cv, 718, 420, 18, C("ffd166"))
    # cream rim light along the top-left dome edge
    polyline(cv, arc_pts(512, 398, 198, 168, 196, 262), 7, CREAM_HI, 0.45)
    polyline(cv, arc_pts(512, 398, 198, 168, 268, 300), 6, CREAM_HI, 0.35)

    # dark face screen
    ell(cv, 512, 418, 158, 128, FACE)
    soft(cv, 452, 350, 95, 55, FACE_L, 0.65, -14)
    # gentle flour veil on the dark face: soft translucent white along
    # the forehead edge and nose only -- never grey clumps on the screen
    soft(cv, 452, 322, 74, 17, FLOUR, 0.34, -8)
    soft(cv, 560, 318, 52, 13, FLOUR, 0.26, 6)
    soft(cv, 512, 424, 11, 24, FLOUR, 0.3)
    dust(cv, 452, 330, 52, 12, 9, rng, 0.4)
    dust(cv, 516, 408, 7, 16, 4, rng, 0.35)
    # blush, cheeks lifted a little with the proud grin
    soft(cv, 392, 470, 34, 20, PINK, 0.85)
    soft(cv, 632, 468, 34, 20, PINK, 0.9)

    # brows raised high: left happily arched, right lifted and confident
    polyline(cv, arc_pts(438, 366, 42, 26, 195, 330), 11, GLOW)
    polyline(cv, arc_pts(586, 352, 42, 24, 200, 335), 11, GLOW)
    # left eye: clean thick happy closed curve, nothing else
    polyline(cv, arc_pts(438, 400, 38, 27, 12, 168), 14, GLOW)
    # right eye: PROUD squint, not sleepy -- lid only just clips the top
    # of a tall iris, big pupil gazing up at the loaf, cheek pushing up
    ell(cv, 586, 412, 36, 45, GLOW)
    ell(cv, 586, 412, 36, 45, FLOUR, 0.3)
    circ(cv, 595, 393, 18, FACE)                          # pupil up at loaf
    circ(cv, 602, 385, 6, FLOUR)
    circ(cv, 588, 402, 3.5, FLOUR, 0.9)
    ell(cv, 586, 362, 40, 19, FACE, 1.0, -5)              # light upper lid
    polyline(cv, arc_pts(586, 368, 37, 18, 15, 165), 8, GLOW)  # lid edge
    polyline(cv, arc_pts(586, 438, 34, 20, 25, 155), 7, GLOW)  # raised cheek line
    # nose with a small flour tip
    circ(cv, 512, 448, 15, TEAL_L)
    circ(cv, 512, 445, 10, FLOUR)
    circ(cv, 507, 440, 4, FLOUR)
    # hopeful grin, a touch thinner, tongue smaller
    grin = arc_pts(516, 452, 82, 62, 18, 152)
    polyline(cv, grin, 12, C("7c3b2e"))
    mouth = [(456, 488), (494, 514), (546, 510), (580, 480),
             (546, 492), (494, 496), (456, 488)]
    cv.fill_poly(mouth, C("8a4436"))
    cv.fill_poly([(474, 492), (496, 500), (544, 497), (564, 486),
                  (544, 492), (496, 494), (474, 492)], FLOUR)   # teeth
    ell(cv, 520, 506, 20, 7, PINK, 0.9)                   # tongue hint

    # ---- forearms in front of the head sides, reaching up to the loaf ----
    for pts, rim in ((((312, 412), (350, 332), (462, 258)), -15),
                     (((714, 412), (700, 350), (678, 296)), 15)):
        polyline(cv, list(pts), 63, TEAL_D)
        polyline(cv, list(pts), 53, TEAL)
        polyline(cv, [(x + rim, y - 6) for x, y in pts], 13, TEAL_L, 0.55)
        polyline(cv, [(x + rim * 1.45, y - 10) for x, y in pts],
                 5, CREAM_HI, 0.45)                        # cream rim light

    # ---- oversized loaf held overhead, sagging under its own weight ----
    # Local frame: u along the loaf (-1 left tip .. 1 right tip),
    # v across it (negative = dome top, positive = underside).
    lcx, lcy, half_len, lang = 585.0, 196.0, 262.0, 14.0
    ax, ay = math.cos(math.radians(lang)), math.sin(math.radians(lang))
    nx, ny = -ay, ax                                       # points downward

    def loaf_pt(u, v):
        return (lcx + ax * u * half_len + nx * v,
                lcy + ay * u * half_len + ny * v)

    def dome_v(u):                                         # lopsided dome:
        # left end rises fat and tall, right end falls away lower
        return -127.0 * max(0.0, 1.0 - u * u) ** 0.50 * (1.0 - 0.24 * u)

    def belly_v(u):                                        # sagging underside
        v = 60.0 * max(0.0, 1.0 - u * u) ** 0.30
        v += 24.0 * math.exp(-((u - 0.02) / 0.44) ** 2)    # belly sags mid-span
        v += 22.0 * math.exp(-((u - 0.58) / 0.30) ** 2)    # right side slumps
        v += 50.0 * max(0.0, (u - 0.40) / 0.60) ** 2       # right tip droops hard
        v -= 13.0 * math.exp(-((u + 0.45) / 0.15) ** 2)    # pressed at left palm
        v -= 13.0 * math.exp(-((u - 0.38) / 0.15) ** 2)    # pressed at right palm
        if abs(u) > 0.88:                                  # rounded tips
            v *= 1.0 - 0.38 * ((abs(u) - 0.88) / 0.12) ** 2
        return v

    # soft loaf shadow across the top of the head and forearms
    soft(cv, 592, 282, 224, 38, C("8a5a30"), 0.36, lang)
    soft(cv, 466, 252, 64, 22, C("8a5a30"), 0.34, lang)
    soft(cv, 676, 306, 60, 21, C("8a5a30"), 0.34, lang)

    # palms UNDER the loaf, drawn before it: most of each palm will be
    # hidden behind the loaf's lower edge, only a crescent peeks below
    palms = []
    for u_palm, thumb_side in ((-0.45, 1), (0.38, -1)):
        bx, by = loaf_pt(u_palm, belly_v(u_palm))
        px, py = bx - nx * 4, by - ny * 4      # palm centre tucked up inside
        palms.append((u_palm, thumb_side, bx, by, px, py))
        ell(cv, px, py + 12, 54, 27, TEAL_D, 1.0, lang)
        ell(cv, px, py + 4, 53, 26, TEAL, 1.0, lang)
        soft(cv, px - 18, py + 14, 24, 11, TEAL_L, 0.5, lang)

    steps = 56
    loaf_outline = [loaf_pt(-1.0 + 2.0 * i / steps,
                            dome_v(-1.0 + 2.0 * i / steps))
                    for i in range(steps + 1)]
    loaf_outline += [loaf_pt(1.0 - 2.0 * i / steps,
                             belly_v(1.0 - 2.0 * i / steps))
                     for i in range(steps + 1)]
    cv.fill_poly(loaf_outline, CRUST)

    # warm light on the dome, darker crust underneath
    top_c = loaf_pt(-0.18, -72)
    soft(cv, top_c[0], top_c[1], 168, 58, CRUST_L, 0.42, lang)
    left_c = loaf_pt(-0.78, -6)
    soft(cv, left_c[0], left_c[1], 62, 74, CRUST_D, 0.38, lang)
    for depth, alpha in ((27.0, 0.5), (13.0, 0.55)):      # underside bands
        band = []
        for i in range(41):
            u = -0.94 + 1.92 * i / 40
            band.append(loaf_pt(u, max(dome_v(u) + 16.0, belly_v(u) - depth)))
        for i in range(41):
            u = 0.98 - 1.92 * i / 40
            band.append(loaf_pt(u, belly_v(u)))
        cv.fill_poly(band, CRUST_D, alpha)
    # cream rim along the dome's top edge
    rim_pts = [loaf_pt(-0.82 + 1.58 * i / 32,
                       dome_v(-0.82 + 1.58 * i / 32) + 7.0)
               for i in range(33)]
    polyline(cv, rim_pts, 7, CREAM_HI, 0.4)

    # matte flour patches dusted over the dome
    for _ in range(30):
        u = rng.uniform(-0.82, 0.78)
        c = loaf_pt(u, dome_v(u) + rng.uniform(12, 54))
        ell(cv, c[0], c[1], rng.uniform(20, 46), rng.uniform(8, 17),
            FLOUR, rng.uniform(0.24, 0.44), lang + rng.uniform(-12, 12))

    # three scoring slashes, unevenly spaced like a first attempt:
    # two crowded toward the fat left end, one lone slash far right
    for u, ln, tilt in ((-0.60, 76, 18), (-0.16, 118, 27), (0.46, 84, 40)):
        c = loaf_pt(u, dome_v(u) + 50)
        ell(cv, c[0], c[1] + 7, ln / 2, 16, CRUST_D, 0.55, lang + tilt)
        ell(cv, c[0], c[1], ln / 2, 13, CRUMB, 1.0, lang + tilt)
        ell(cv, c[0], c[1] - 5, ln / 2 - 15, 6.5, C("fff2d8"), 0.95, lang + tilt)

    # ---- fingertips curling up over the front lower edge ----
    # The palms themselves stay hidden under the loaf (drawn earlier);
    # only short fingertip hooks grip the crust, with a firm contact
    # shadow squeezed between loaf and palm so the weight reads.
    for u_palm, thumb_side, bx, by, px, py in palms:
        # contact shadow: dark band hugging the belly at the palm,
        # plus shade cast down onto the visible palm crescent
        ell(cv, bx + nx * 6, by + ny * 6, 56, 15, C("5d360f"), 0.55, lang)
        soft(cv, px, py + 22, 46, 14, C("124f4b"), 0.55, lang)
        for off, flen in ((-32, 17), (-11, 23), (10, 21), (30, 15)):
            # base sits right at the lower edge, tip hooks up the front
            fx = bx + ax * off + nx * 7
            fy = by + ay * off + ny * 7
            mx = fx - nx * flen * 0.55
            my = fy - ny * flen * 0.55
            tx = mx - nx * flen * 0.5 + ax * off * 0.10
            ty = my - ny * flen * 0.5 + ay * off * 0.10
            line(cv, fx + 3, fy + 4, tx + 3, ty + 4, 18, C("6e3f14"), 0.45)
            line(cv, fx, fy, mx, my, 18, TEAL)
            line(cv, mx, my, tx, ty, 16, TEAL)
            circ(cv, tx, ty, 8, TEAL)
            circ(cv, tx - nx * 3, ty - ny * 3, 4.6, TEAL_L)   # fingertip pad
            circ(cv, tx + ax * 5, ty + ay * 5, 2.8, FLOUR, 0.8)
        # thumb tip peeking around the inner side of the crust edge
        tx0 = bx + ax * 46 * thumb_side + nx * 8
        ty0 = by + ay * 46 * thumb_side + ny * 8
        tx1 = tx0 - nx * 20 - ax * 8 * thumb_side
        ty1 = ty0 - ny * 20 - ay * 8 * thumb_side
        line(cv, tx0 + 3, ty0 + 4, tx1 + 3, ty1 + 4, 16, C("6e3f14"), 0.4)
        line(cv, tx0, ty0, tx1, ty1, 16, TEAL)
        circ(cv, tx1, ty1, 8, TEAL_L)
        # soft flour veil on the visible palm crescent
        soft(cv, px + 8, py + 24, 30, 10, FLOUR, 0.4, lang)
        dust(cv, px + 4, py + 26, 24, 8, 5, rng, 0.4)

    # ---- crumbs and flour shed mostly from the drooping right end ----
    tip_x, tip_y = loaf_pt(0.97, belly_v(0.97))
    for _ in range(26):
        t = rng.random()
        # falling particles are mostly pale flour, a rare light crumb
        pick = rng.random()
        col = FLOUR if pick < 0.72 else (CRUMB if pick < 0.92 else CRUST_L)
        circ(cv, tip_x + rng.uniform(-16, 34) + t * 18,
             tip_y + 16 + t * 272 + rng.uniform(-10, 10),
             rng.uniform(2.6, 6.0), col, 0.92)
    soft(cv, tip_x + 12, tip_y + 74, 17, 13, FLOUR, 0.7)
    soft(cv, tip_x + 2, tip_y + 168, 13, 10, FLOUR, 0.6)
    dust(cv, tip_x - 6, tip_y + 8, 22, 10, 10, rng, 0.9)
    for _ in range(6):                                     # a few from mid-sag
        c = loaf_pt(rng.uniform(-0.15, 0.2), belly_v(0.0))
        circ(cv, c[0] + rng.uniform(-14, 14), c[1] + rng.uniform(14, 64),
             rng.uniform(2.5, 5.0), FLOUR, 0.9)


# ---- PNG output -----------------------------------------------------------

def downsample(buf):
    out = bytearray(SIZE * SIZE * 3)
    for y in range(SIZE):
        r0 = (2 * y) * W * 3
        r1 = (2 * y + 1) * W * 3
        o = y * SIZE * 3
        for x in range(SIZE):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            j = o + 3 * x
            out[j] = (buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3]) >> 2
            out[j + 1] = (buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1] + buf[i1 + 4]) >> 2
            out[j + 2] = (buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2] + buf[i1 + 5]) >> 2
    return out


def png_bytes(rgb):
    raw = bytearray()
    stride = SIZE * 3
    for y in range(SIZE):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    cv = Canvas()
    draw(cv)
    data = png_bytes(downsample(cv.buf))
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "entry.png")
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, 0o644)


if __name__ == "__main__":
    main()
