#!/usr/bin/env python3
"""Night Shift Operator -- retro-futuristic mission patch.

Pure Python stdlib (no PIL/numpy): the scene is rasterised as flat-colour
shapes into a palette-indexed buffer at 2x supersampling, box-downsampled
to 1024x1024 for clean anti-aliased edges, and encoded as PNG with
zlib + struct.

Output: /output/entry.png  (override with the ENTRY_PNG env var for tests)
"""

import math
import os
import struct
import zlib

SS = 2                      # supersampling factor
SIZE = 1024                 # final image size
W = SIZE * SS               # raster buffer size

# ---------------------------------------------------------------- palette
PALETTE = [
    (7, 11, 30),        # 0  bg deep space navy
    (18, 32, 77),       # 1  field indigo
    (27, 47, 102),      # 2  field lighter band
    (244, 233, 212),    # 3  cream
    (255, 122, 26),     # 4  signal orange
    (255, 180, 58),     # 5  amber
    (230, 59, 46),      # 6  retro red
    (63, 227, 216),     # 7  visor cyan
    (13, 23, 56),       # 8  navy ink (lettering)
    (217, 79, 142),     # 9  magenta
    (10, 18, 46),       # 10 face plate
    (143, 163, 200),    # 11 steel blue-grey
    (255, 255, 255),    # 12 white
    (194, 78, 14),      # 13 burnt orange shade
    (14, 90, 99),       # 14 deep teal
    (14, 22, 56),       # 15 shadow / halftone dot
    (255, 214, 140),    # 16 pale amber
]
(BG, FIELD, FIELD2, CREAM, ORANGE, AMBER, RED, CYAN, INK, MAGENTA,
 FACE, STEEL, WHITE, SHADE, TEAL, SHADOW, PALE) = range(len(PALETTE))

buf = bytearray(W * W)


def _span(y, x0, x1, color):
    """Fill horizontal span [x0, x1) on row y (buffer coords), clipped."""
    if y < 0 or y >= W:
        return
    if x0 < 0:
        x0 = 0
    if x1 > W:
        x1 = W
    if x1 <= x0:
        return
    base = y * W
    buf[base + x0:base + x1] = bytes([color]) * (x1 - x0)


def fill_rect(x, y, w, h, color):
    x0, y0 = int(round(x * SS)), int(round(y * SS))
    x1, y1 = int(round((x + w) * SS)), int(round((y + h) * SS))
    for yy in range(y0, y1):
        _span(yy, x0, x1, color)


def fill_circle(cx, cy, r, color):
    cyb, rb = cy * SS, r * SS
    y0, y1 = int(math.floor(cyb - rb)), int(math.ceil(cyb + rb))
    for yy in range(y0, y1):
        dy = yy + 0.5 - cyb
        if abs(dy) >= rb:
            continue
        dx = math.sqrt(rb * rb - dy * dy)
        _span(yy, int(round(cx * SS - dx)), int(round(cx * SS + dx)), color)


def fill_ellipse(cx, cy, rx, ry, color):
    cyb, ryb = cy * SS, ry * SS
    y0, y1 = int(math.floor(cyb - ryb)), int(math.ceil(cyb + ryb))
    for yy in range(y0, y1):
        dy = (yy + 0.5 - cyb) / ryb
        if abs(dy) >= 1.0:
            continue
        dx = rx * SS * math.sqrt(1.0 - dy * dy)
        _span(yy, int(round(cx * SS - dx)), int(round(cx * SS + dx)), color)


def fill_polygon(points, color):
    """Even-odd scanline fill. Points in image coords; may contain several
    sub-polygons separated by None (for rings / holes)."""
    polys, cur = [], []
    for p in points:
        if p is None:
            if cur:
                polys.append(cur)
                cur = []
        else:
            cur.append((p[0] * SS, p[1] * SS))
    if cur:
        polys.append(cur)
    edges = []
    for poly in polys:
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            if y0 != y1:
                edges.append((y0, y1, x0, x1))
    if not edges:
        return
    ymin = int(math.floor(min(min(e[0], e[1]) for e in edges)))
    ymax = int(math.ceil(max(max(e[0], e[1]) for e in edges)))
    for yy in range(ymin, ymax):
        yc = yy + 0.5
        xs = []
        for (y0, y1, x0, x1) in edges:
            if (y0 <= yc < y1) or (y1 <= yc < y0):
                xs.append(x0 + (yc - y0) * (x1 - x0) / (y1 - y0))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _span(yy, int(round(xs[i])), int(round(xs[i + 1])), color)


def ellipse_points(cx, cy, rx, ry, rot_deg=0.0, n=160, a0=0.0, a1=360.0):
    rot = math.radians(rot_deg)
    cr, sr = math.cos(rot), math.sin(rot)
    pts = []
    steps = max(8, int(n * abs(a1 - a0) / 360.0))
    for i in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * i / steps)
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
    return pts


def ring(cx, cy, r_out, r_in, color):
    pts = ellipse_points(cx, cy, r_out, r_out, n=220)
    pts.append(None)
    pts += ellipse_points(cx, cy, r_in, r_in, n=220)
    fill_polygon(pts, color)


def rounded_rect_points(x, y, w, h, r, seg=10):
    pts = []
    for (cx, cy, a0) in [(x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                         (x + r, y + h - r, 90), (x + r, y + r, 180)]:
        for i in range(seg + 1):
            a = math.radians(a0 + 90.0 * i / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def bar(p1, p2, width, color):
    """Thick line segment with square caps (a quad)."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln * width / 2.0, dx / ln * width / 2.0
    fill_polygon([(p1[0] + nx, p1[1] + ny), (p2[0] + nx, p2[1] + ny),
                  (p2[0] - nx, p2[1] - ny), (p1[0] - nx, p1[1] - ny)], color)


def capsule(p1, p2, width, color):
    bar(p1, p2, width, color)
    fill_circle(p1[0], p1[1], width / 2.0, color)
    fill_circle(p2[0], p2[1], width / 2.0, color)


def sparkle(cx, cy, r, color):
    """Four-point star."""
    k = r * 0.22
    fill_polygon([(cx, cy - r), (cx + k, cy - k), (cx + r, cy),
                  (cx + k, cy + k), (cx, cy + r), (cx - k, cy + k),
                  (cx - r, cy), (cx - k, cy - k)], color)


# ------------------------------------------------------------------- font
# Block glyphs on a 5x7 grid.  Each glyph: list of rects (x, y, w, h) and/or
# diagonal bars ("bar", x1, y1, x2, y2, width).  y grows downward.
GLYPHS = {
    'A': [('bar', 0.4, 7, 2.5, 0, 1.05), ('bar', 4.6, 7, 2.5, 0, 1.05),
          (1.1, 4.3, 2.8, 0.95)],
    'E': [(0, 0, 1.05, 7), (0, 0, 5, 1.05), (0, 2.95, 4.1, 1.05),
          (0, 5.95, 5, 1.05)],
    'F': [(0, 0, 1.05, 7), (0, 0, 5, 1.05), (0, 2.95, 4.1, 1.05)],
    'G': [(0.9, 0, 3.4, 1.05), (0, 0.9, 1.05, 5.2), (0.9, 5.95, 3.4, 1.05),
          (3.95, 3.1, 1.05, 3.2), (2.4, 3.1, 2.6, 1.05)],
    'H': [(0, 0, 1.05, 7), (3.95, 0, 1.05, 7), (0, 2.95, 5, 1.05)],
    'I': [(1, 0, 3, 1.05), (1.95, 0, 1.1, 7), (1, 5.95, 3, 1.05)],
    'M': [(0, 0, 1.05, 7), (3.95, 0, 1.05, 7),
          ('bar', 0.5, 0.2, 2.5, 3.6, 1.0), ('bar', 4.5, 0.2, 2.5, 3.6, 1.0)],
    'N': [(0, 0, 1.05, 7), (3.95, 0, 1.05, 7),
          ('bar', 0.55, 0.3, 4.45, 6.7, 1.0)],
    'O': [(0.95, 0, 3.1, 1.05), (0, 0.95, 1.05, 5.1),
          (3.95, 0.95, 1.05, 5.1), (0.95, 5.95, 3.1, 1.05)],
    'P': [(0, 0, 1.05, 7), (0, 0, 4.2, 1.05), (3.95, 0, 1.05, 4.0),
          (0, 2.95, 4.2, 1.05)],
    'R': [(0, 0, 1.05, 7), (0, 0, 4.2, 1.05), (3.95, 0, 1.05, 4.0),
          (0, 2.95, 4.2, 1.05), ('bar', 2.3, 3.6, 4.7, 7, 1.05)],
    'S': [(0.6, 0, 3.9, 1.05), (0, 0, 1.05, 3.6), (0.5, 2.95, 4.0, 1.05),
          (3.95, 3.4, 1.05, 3.6), (0.5, 5.95, 3.9, 1.05)],
    'T': [(0, 0, 5, 1.05), (1.95, 0, 1.1, 7)],
    'U': [(0, 0, 1.05, 6.1), (3.95, 0, 1.05, 6.1), (0.95, 5.95, 3.1, 1.05)],
    '0': [(0.95, 0, 3.1, 1.05), (0, 0.95, 1.05, 5.1),
          (3.95, 0.95, 1.05, 5.1), (0.95, 5.95, 3.1, 1.05)],
    '2': [(0.6, 0, 3.9, 1.05), (3.95, 0, 1.05, 3.6), (0.5, 2.95, 4.0, 1.05),
          (0, 3.4, 1.05, 3.6), (0, 5.95, 5, 1.05)],
    '7': [(0, 0, 5, 1.05), ('bar', 4.5, 0.4, 1.6, 7, 1.05)],
    '8': [(0.7, 0, 3.6, 1.05), (0, 0, 1.05, 3.6), (3.95, 0, 1.05, 3.6),
          (0.5, 2.95, 4.0, 1.05), (0, 3.4, 1.05, 3.6), (3.95, 3.4, 1.05, 3.6),
          (0.7, 5.95, 3.6, 1.05)],
    '.': [(1.95, 5.9, 1.1, 1.1)],
    '-': [(0.7, 2.95, 3.6, 1.05)],
    '*': [('bar', 2.5, 0.6, 2.5, 6.4, 1.0), ('bar', 0.4, 2.0, 4.6, 5.0, 1.0),
          ('bar', 4.6, 2.0, 0.4, 5.0, 1.0)],
    ' ': [],
}


def draw_glyph(ch, origin, right, down, unit, color):
    """Draw one glyph. origin = centre; right/down = unit basis vectors."""
    def pt(lx, ly):
        ax = (lx - 2.5) * unit
        ay = (ly - 3.5) * unit
        return (origin[0] + right[0] * ax + down[0] * ay,
                origin[1] + right[1] * ax + down[1] * ay)
    for item in GLYPHS.get(ch, []):
        if item[0] == 'bar':
            _, x1, y1, x2, y2, wd = item
            bar(pt(x1, y1), pt(x2, y2), wd * unit, color)
        else:
            x, y, w, h = item
            fill_polygon([pt(x, y), pt(x + w, y), pt(x + w, y + h),
                          pt(x, y + h)], color)


def arc_text(text, cx, cy, radius, unit, pitch_deg, color, top=True):
    """Letterspaced text following the patch ring."""
    n = len(text)
    start = -(n - 1) / 2.0 * pitch_deg
    for i, ch in enumerate(text):
        phi = math.radians(start + i * pitch_deg)
        if top:
            origin = (cx + radius * math.sin(phi), cy - radius * math.cos(phi))
            right = (math.cos(phi), math.sin(phi))
            down = (-math.sin(phi), math.cos(phi))
        else:
            origin = (cx + radius * math.sin(phi), cy + radius * math.cos(phi))
            right = (math.cos(phi), -math.sin(phi))
            down = (math.sin(phi), math.cos(phi))
        if ch != ' ':
            draw_glyph(ch, origin, right, down, unit, color)


def straight_text(text, cx, cy, unit, pitch, color):
    n = len(text)
    x = cx - (n - 1) / 2.0 * pitch
    for ch in text:
        if ch != ' ':
            draw_glyph(ch, (x, cy), (1.0, 0.0), (0.0, 1.0), unit, color)
        x += pitch


# ------------------------------------------------------------------ scene
def render():
    cx = cy = 512.0

    # background: flat navy, halftone dots, faint stars, double frame
    fill_rect(0, 0, SIZE, SIZE, BG)
    for gy in range(48, SIZE, 64):
        for gx in range(48, SIZE, 64):
            fill_circle(gx + (32 if (gy // 64) % 2 else 0), gy, 3.2, SHADOW)
    seed = 2087
    def rnd():
        nonlocal seed
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        return seed / 0x7FFFFFFF
    for _ in range(90):
        x, y = rnd() * SIZE, rnd() * SIZE
        if math.hypot(x - cx, y - cy) > 500:
            fill_circle(x, y, 1.6 + rnd() * 1.8, STEEL)
    for inset, col in [(26, CREAM), (38, ORANGE)]:
        wdt = 3
        fill_rect(inset, inset, SIZE - 2 * inset, wdt, col)
        fill_rect(inset, SIZE - inset - wdt, SIZE - 2 * inset, wdt, col)
        fill_rect(inset, inset, wdt, SIZE - 2 * inset, col)
        fill_rect(SIZE - inset - wdt, inset, wdt, SIZE - 2 * inset, col)

    # patch drop shadow, then the field
    fill_circle(cx + 16, cy + 20, 480, SHADOW)
    fill_circle(cx, cy, 480, FIELD)

    # retro horizon stripes clipped by the ring drawn later
    stripes = [(618, 26, MAGENTA), (652, 30, RED), (690, 34, ORANGE),
               (732, 38, AMBER), (778, 44, PALE)]
    for (y, h, col) in stripes:
        fill_rect(60, y, SIZE - 120, h, col)

    # starfield inside the field
    for _ in range(150):
        a = rnd() * 2 * math.pi
        r = 60 + rnd() * 340
        x, y = cx + r * math.cos(a), cy - 60 + r * math.sin(a) * 0.92
        if y > 600 or math.hypot(x - cx, y - 470) < 215:
            continue
        if rnd() < 0.16:
            sparkle(x, y, 7 + rnd() * 8, CREAM)
        else:
            fill_circle(x, y, 1.8 + rnd() * 2.4,
                        CREAM if rnd() < 0.7 else CYAN)

    # big crescent moon, upper right behind the operator: polygon between
    # the two circle intersection points, so no cut-circle seam shows
    oc, orr = (668.0, 300.0), 148.0
    ic, irr = (606.0, 258.0), 130.0
    d = math.hypot(ic[0] - oc[0], ic[1] - oc[1])
    base = math.atan2(ic[1] - oc[1], ic[0] - oc[0])
    ao = math.acos((d * d + orr * orr - irr * irr) / (2 * d * orr))
    ai = math.acos((d * d + irr * irr - orr * orr) / (2 * d * irr))
    crescent = []
    for i in range(121):  # outer arc, the side away from the inner centre
        a = base + ao + (2 * math.pi - 2 * ao) * i / 120
        crescent.append((oc[0] + orr * math.cos(a), oc[1] + orr * math.sin(a)))
    for i in range(121):  # inner arc back between the same two points
        a = base + math.pi - ai + (2 * ai) * i / 120
        crescent.append((ic[0] + irr * math.cos(a), ic[1] + irr * math.sin(a)))
    fill_polygon(crescent, AMBER)
    sparkle(792, 196, 26, CREAM)
    sparkle(238, 250, 20, CREAM)
    sparkle(196, 420, 13, CYAN)

    # orbital ring (back half first, front arc redrawn over the collar)
    ring_pts = ellipse_points(cx, 518, 356, 112, rot_deg=-16, n=220)
    inner_pts = ellipse_points(cx, 518, 338, 98, rot_deg=-16, n=220)
    fill_polygon(ring_pts + [None] + inner_pts, ORANGE)
    # satellite riding the ring, upper left
    sx, sy = 232, 372
    fill_circle(sx, sy, 17, CREAM)
    fill_circle(sx, sy, 17, CREAM)
    ring(sx, sy, 17, 12, INK)
    fill_circle(sx, sy, 6, RED)
    capsule((sx - 44, sy - 16), (sx - 20, sy - 7), 9, STEEL)
    capsule((sx + 20, sy + 7), (sx + 44, sy + 16), 9, STEEL)

    # ------------------------------------------------ robot operator head
    # collar / shoulders
    fill_polygon([(352, 742), (672, 742), (716, 836), (308, 836)], TEAL)
    fill_polygon([(352, 742), (672, 742), (690, 788), (334, 788)], SHADE)
    fill_circle(cx, 768, 20, AMBER)
    ring(cx, 768, 20, 14, INK)
    fill_circle(cx, 768, 7, RED)
    # neck
    fill_rect(472, 656, 80, 96, STEEL)
    for i in range(3):
        fill_rect(472, 672 + i * 26, 80, 9, INK)
    # ear discs
    for ex in (330, 694):
        fill_circle(ex, 492, 44, ORANGE)
        ring(ex, 492, 44, 34, INK)
        fill_circle(ex, 492, 15, CREAM)
        fill_circle(ex, 492, 6, INK)
    # helmet dome (cream shell) with ink outline effect via layered shapes
    fill_polygon(rounded_rect_points(338, 268, 348, 408, 150), INK)
    fill_polygon(rounded_rect_points(352, 282, 320, 380, 138), CREAM)
    # dome stripe
    fill_polygon(rounded_rect_points(478, 282, 68, 120, 30), ORANGE)
    fill_rect(478, 372, 68, 30, CREAM)
    # antenna + star
    capsule((cx, 282), (cx, 196), 13, STEEL)
    sparkle(cx, 168, 34, AMBER)
    fill_circle(cx, 168, 8, RED)
    # face plate
    fill_polygon(rounded_rect_points(388, 372, 248, 252, 92), FACE)
    # brow band
    fill_polygon(rounded_rect_points(388, 372, 248, 58, 28), TEAL)
    fill_rect(388, 402, 248, 28, TEAL)
    for i in range(5):
        fill_circle(440 + i * 36, 401, 8, CYAN if i % 2 == 0 else AMBER)
    # eyes: two big glowing lenses with highlights
    for ex in (458, 566):
        fill_circle(ex, 492, 37, CYAN)
        ring(ex, 492, 37, 30, INK)
        fill_circle(ex, 492, 15, INK)
        fill_circle(ex - 11, 478, 8, WHITE)
    # cheek vents
    for side in (-1, 1):
        for i in range(3):
            x0 = cx + side * 88
            capsule((x0, 548 + i * 18), (x0 + side * 26, 548 + i * 18),
                    8, STEEL)
    # mouth grille
    fill_polygon(rounded_rect_points(452, 566, 120, 40, 18), INK)
    for i in range(5):
        fill_rect(468 + i * 22, 574, 9, 24, CYAN)

    # orbital ring front arc over the collar
    front_out = ellipse_points(cx, 518, 356, 112, rot_deg=-16, n=220,
                               a0=18, a1=162)
    front_in = ellipse_points(cx, 518, 338, 98, rot_deg=-16, n=220,
                              a0=162, a1=18)
    fill_polygon(front_out + front_in, ORANGE)

    # ------------------------------------------------ patch rings + mask
    ring(cx, cy, 480, 416, CREAM)
    ring(cx, cy, 416, 404, ORANGE)
    ring(cx, cy, 480, 470, INK)
    # stitch dashes on the cream band
    for i in range(72):
        a = math.radians(i * 5)
        x, y = cx + 465 * math.cos(a), cy + 465 * math.sin(a)
        fill_circle(x, y, 2.9, SHADE)
    # mask everything outside the patch back to background
    for yy in range(W):
        dy = yy + 0.5 - cy * SS
        r = 480 * SS
        if abs(dy) >= r:
            _span(yy, 0, W, BG)
        else:
            dx = math.sqrt(r * r - dy * dy)
            _span(yy, 0, int(round(cx * SS - dx)), BG)
            _span(yy, int(round(cx * SS + dx)), W, BG)
    # redraw frame + bg stars that the mask may have clipped at corners
    for inset, col in [(26, CREAM), (38, ORANGE)]:
        wdt = 3
        fill_rect(inset, inset, SIZE - 2 * inset, wdt, col)
        fill_rect(inset, SIZE - inset - wdt, SIZE - 2 * inset, wdt, col)
        fill_rect(inset, inset, wdt, SIZE - 2 * inset, col)
        fill_rect(SIZE - inset - wdt, inset, wdt, SIZE - 2 * inset, col)

    # ------------------------------------------------ lettering
    arc_text("NIGHT SHIFT OPERATOR", cx, cy, 440, 6.4, 6.1, INK, top=True)
    arc_text("EST. 2087", cx, cy, 440, 5.6, 5.6, INK, top=False)
    sparkle(150, 758, 16, SHADE)
    sparkle(874, 758, 16, SHADE)

    # ribbon banner across the lower field
    fill_polygon([(196, 806), (828, 806), (852, 842), (828, 878),
                   (196, 878), (172, 842)], INK)
    fill_polygon([(206, 814), (818, 814), (840, 842), (818, 870),
                   (206, 870), (184, 842)], ORANGE)
    for fx in (206, 818):  # fold shading
        fill_polygon([(fx, 814), (fx + (26 if fx < 512 else -26), 842),
                      (fx, 870)], SHADE)
    straight_text("AUTONOMOUS UNIT", cx, 842, 5.4, 39, CREAM)


# ------------------------------------------------------------------- PNG
def downsample_to_rgb():
    """2x2 box average of the indexed buffer -> packed RGB rows."""
    pr = bytes(c[0] for c in PALETTE)
    pg = bytes(c[1] for c in PALETTE)
    pb = bytes(c[2] for c in PALETTE)
    out = bytearray()
    b = buf
    for y in range(SIZE):
        r0 = (2 * y) * W
        r1 = r0 + W
        row = bytearray(SIZE * 3)
        j = 0
        for x in range(SIZE):
            i0 = r0 + 2 * x
            i1 = r1 + 2 * x
            a, c, d, e = b[i0], b[i0 + 1], b[i1], b[i1 + 1]
            row[j] = (pr[a] + pr[c] + pr[d] + pr[e] + 2) >> 2
            row[j + 1] = (pg[a] + pg[c] + pg[d] + pg[e] + 2) >> 2
            row[j + 2] = (pb[a] + pb[c] + pb[d] + pb[e] + 2) >> 2
            j += 3
        out.append(0)  # filter: none
        out += row
    return bytes(out)


def write_png(path, raw):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
           chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    render()
    raw = downsample_to_rgb()
    out = os.environ.get("ENTRY_PNG", "/output/entry.png")
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    size = write_png(out, raw)
    print(f"wrote {out} ({size} bytes, {SIZE}x{SIZE})")


if __name__ == "__main__":
    main()
