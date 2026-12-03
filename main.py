"""The Last Lantern. An offline, deterministic illustration renderer."""

import binascii
from math import atan2, cos, exp, hypot, pi, sin, sqrt
from pathlib import Path
import random
import struct
import sys
import zlib


SIZE = 768
TAU = 2 * pi
rng = random.Random(1817)
pixels = bytearray(SIZE * SIZE * 3)


def clamp(value, low=0, high=1):
    return min(high, max(low, value))


def mix(a, b, amount):
    return tuple(p + (q - p) * amount for p, q in zip(a, b))


def put(x, y, rgb, alpha=1):
    if alpha <= 0:
        return
    i = 3 * (y * SIZE + x)
    if alpha >= 1:
        pixels[i] = int(clamp(rgb[0], 0, 255))
        pixels[i + 1] = int(clamp(rgb[1], 0, 255))
        pixels[i + 2] = int(clamp(rgb[2], 0, 255))
    else:
        for k, value in enumerate(rgb):
            old = pixels[i + k]
            pixels[i + k] = int(clamp(old + (value - old) * alpha + 0.5, 0, 255))


def ellipse(cx, cy, rx, ry, paint, tilt=0, feather=1.4, almond=0):
    """Fill an antialiased ellipse. A shader receives its local coordinates."""
    c, s = cos(tilt), sin(tilt)
    padx = hypot(c * rx, s * ry) + feather
    pady = hypot(s * rx, c * ry) + feather
    resolution = min(rx, ry) / feather
    shader = paint if callable(paint) else None
    for y in range(max(0, int(cy - pady)), min(SIZE, int(cy + pady) + 1)):
        dy = y + 0.5 - cy
        for x in range(max(0, int(cx - padx)), min(SIZE, int(cx + padx) + 1)):
            dx = x + 0.5 - cx
            u, v = (c * dx + s * dy) / rx, (c * dy - s * dx) / ry
            if almond:
                v /= 1 - almond * min(1, u*u)
            rr = u * u + v * v
            if rr > (1 + 0.5 / resolution) ** 2:
                continue
            alpha = min(1, (1 - sqrt(rr)) * resolution + 0.5)
            color = shader(u, v, min(1, rr), x, y) if shader else paint
            if len(color) == 4:
                color, opacity = color[:3], color[3]
                alpha *= opacity
            put(x, y, color, alpha)


def dab(cx, cy, radius, ink, opacity):
    for y in range(max(0, int(cy - radius - 0.5)), min(SIZE, int(cy + radius + 1))):
        for x in range(max(0, int(cx - radius - 0.5)), min(SIZE, int(cx + radius + 1))):
            weight = radius + 0.5 - hypot(x + 0.5 - cx, y + 0.5 - cy)
            if weight > 0:
                put(x, y, ink, min(1, weight) * opacity)


def line(x, y, endx, endy, width, ink, opacity=1, taper=0.65):
    steps = max(1, round(hypot(endx - x, endy - y) / max(0.66, width * 0.62)))
    for i in range(steps + 1):
        t = i / steps
        dab(x + (endx - x) * t, y + (endy - y) * t,
            width * (1 - t * taper), ink, opacity * (1 - t * 0.50))


def bezier(a, b, c, d, t):
    u = 1 - t
    return tuple(u**3 * a[i] + 3 * u * u * t * b[i] + 3 * u * t * t * c[i] + t**3 * d[i]
                 for i in range(2))


def curve(points, width, ink, opacity=1, taper=0.62):
    steps = max(6, int(sum(hypot(a[0] - b[0], a[1] - b[1])
                           for a, b in zip(points, points[1:])) / max(0.7, width * 0.62)))
    for i in range(steps + 1):
        t = i / steps
        x, y = bezier(*points, t)
        dab(x, y, width * (1 - taper * t), ink, opacity * (1 - 0.36 * t))


def silhouette(points, shader):
    """Scan-convert a closed cubic outline, then antialias its edges."""
    contour = []
    for i in range(0, len(points) - 1, 3):
        contour.extend(bezier(*points[i:i + 4], j / 32) for j in range(32))
    edges = list(zip(contour, contour[1:] + contour[:1]))
    for y in range(max(0, int(min(p[1] for p in contour))),
                   min(SIZE, int(max(p[1] for p in contour)) + 1)):
        segments = []
        level = y + 0.5
        for (x1, y1), (x2, y2) in edges:
            if min(y1, y2) <= level < max(y1, y2):
                segments.append(x1 + (level - y1) * (x2 - x1) / (y2 - y1))
        segments.sort()
        for left, right in zip(segments[::2], segments[1::2]):
            for x in range(max(0, int(left)), min(SIZE, int(right) + 1)):
                alpha = max(0, min(x + 1, right) - max(x, left))
                put(x, y, shader(x, y), alpha)


def haze(cx, cy, rx, ry, color, strength, power=2):
    ellipse(cx, cy, rx, ry, lambda u, v, r, x, y: (*color, strength * (1-r)**power))


def backdrop():
    for y in range(SIZE):
        t = y / SIZE
        for x in range(SIZE):
            u = x / SIZE
            window = exp(-((u - .20) * 2.4)**2 - ((t - .30) * 2.6)**2)
            candle = exp(-((u - .79) * 4.4)**2 - ((t - .61) * 3.8)**2)
            edge = clamp(((u-.5)**2 + (t-.46)**2) * 1.9)
            ripple = 2 * sin(x * .022 + y * .023) * window
            pane = exp(-((x-97+.022*y)/13)**2) * window
            frame = exp(-((x-79+.022*y)/9)**2) * window
            grain = rng.uniform(-1.7, 1.7)
            put(x, y, (14 + 24*window + 23*candle - 9*edge + grain + ripple + 5*pane - 6*frame,
                       28 + 53*window + 11*candle - 16*edge + grain + 9*pane - 10*frame,
                       40 + 56*window - 19*edge + grain + 12*pane - 12*frame))
    shafts = [(104, 163, 63, 300, .19), (206, 151, 29, 211, .17),
              (686, 273, 33, 306, .10), (37, 429, 28, 239, .17)]
    for cx, cy, rx, ry, alpha in shafts:
        haze(cx, cy, rx, ry, (96, 146, 158), alpha)
    for _ in range(115):
        x, y = rng.uniform(-20, 788), rng.uniform(26, 735)
        if ((x - 378) / 250)**2 + ((y - 404) / 303)**2 < 1:
            continue
        radius = rng.uniform(1.8, 15) ** 1.12
        ink = rng.choice([(121, 191, 180), (230, 178, 105), (140, 175, 183)])
        haze(x, y, radius, radius * rng.uniform(.7, 1.3), ink, rng.uniform(.12, .37), 1.4)
    for _ in range(70):
        x, y = rng.randrange(SIZE), rng.randrange(44, 655)
        length = rng.uniform(5, 31)
        line(x, y, x - length*.30, y+length, rng.uniform(.27, .65), (131, 173, 183), .15)


def ear(cx, cy, side):
    def points(coords):
        return [(cx + side*x, cy+y) for x, y in coords]

    outside = points([(-61,158),(-86,119),(-93,19),(-67,-43),
                      (-58,-61),(-46,-59),(-31,-48),
                      (17,-17),(58,37),(81,93),
                      (71,134),(11,171),(-61,158)])
    inside = points([(-53,126),(-69,91),(-73,18),(-56,-32),
                     (-50,-44),(-43,-42),(-35,-35),
                     (3,-9),(38,38),(58,83),
                     (50,111),(-17,146),(-53,126)])

    def outer_color(x, y):
        h = clamp((y - cy + 47) / 170)
        shine = exp(-((x - (cx - side*61)) / 25)**2)
        return mix((235, 178, 119), (108, 64, 58), .26 + .59*h - .24*shine)

    def inner_color(x, y):
        h = clamp((y - cy + 32) / 150)
        shine = exp(-((x - (cx - side*47)) / 25)**2)
        return mix((226, 143, 127), (96, 54, 64), .19 + .65*h - .20*shine)

    silhouette(outside, outer_color)
    silhouette(inside, inner_color)
    for _ in range(360):
        t = rng.uniform(.05, .95)
        x, y = bezier(*outside[6:10], t)
        if y > cy+70:
            continue
        length = rng.uniform(1.7, 10)
        color = mix(outer_color(x, y), (251, 192, 132), rng.random()*.55)
        line(x - side*rng.uniform(1, 10), y+2, x+side*length, y-length*.83,
             rng.uniform(.23,.62), color, rng.uniform(.18,.48))
    for _ in range(670):
        t = rng.random()**.9
        x, y = bezier(*outside[:4], t)
        length = rng.uniform(2, 13)
        line(x + rng.uniform(-1, 5)*side, y + rng.uniform(-8, 8),
             x - length*side, y - length*.75, rng.uniform(.22, .80),
             (251, 201, 153), rng.uniform(.12, .40))
    for _ in range(780):
        t = rng.uniform(.06, .94)
        x, y = bezier(*inside[:4], t)
        x += rng.uniform(1, 47)*side
        y += rng.uniform(-4, 13)
        if y > cy + 100:
            continue
        distance = rng.uniform(2, 22)
        line(x, y, x + distance * side, y - distance*.90, rng.uniform(.24,.69),
             rng.choice([(249, 185, 151), (239, 154, 128), (122, 61, 68)]), .23)


def coat(u, v, rr, x, y):
    z = sqrt(max(0, 1-rr))
    light = clamp(.48 + .53*z - .35*u - .31*v)
    rust = mix((93, 52, 52), (227, 155, 92), light)
    mask = exp(-((u+.06)/.32)**2 - ((v-.36)/.53)**2)
    bib = exp(-((u+.07)/.80)**4 - ((v-.76)/.45)**2)
    cheeks = exp(-((abs(u)-.46)/.32)**2 - ((v-.42)/.24)**2)
    color = mix(rust, mix((130, 105, 108), (255, 228, 184), light),
                clamp(mask*.78 + bib*.72 + cheeks*.53))
    brow = exp(-((abs(u-.022)-.40)/.23)**2 - ((v+.28+.10*abs(u))/.105)**2)
    tear = exp(-((abs(u-.023)-.42)/.25)**2 - ((v-.21+.05*abs(u))/.101)**2)
    color = mix(color, (255, 204, 135), .49*brow)
    color = mix(color, (228, 188, 147), .29*tear)
    crown = clamp((-v+.03)*1.75) * exp(-((u+.02)/.58)**4)
    ridge = exp(-((abs(u+.048) - (.095 + .22*(-v)**2)) / .047)**2)
    ridge += .66*exp(-((abs(u+.03) - (.24 + .22*(-v)**2)) / .047)**2)
    break_up = .012*sin(94*v+41*u) + .027*sin(46*v-14*u)
    flank = exp(-((abs(u) - .83)/.22)**2) * (sin(27*(v+break_up) + 13*u*u)+1)**4 / 16
    shadow = clamp(.47*crown*ridge + .37*flank*(1-.53*cheeks))
    color = mix(color, (90, 48, 54), shadow)
    rim = exp(-((z-.11)/.16)**2) * clamp(-u*.6-v*.60) * .65
    copper = exp(-((u-.90)/.19)**2 - ((v-.48)/.49)**2) * .68
    color = mix(color, (255, 209, 145), rim + copper)
    waves = (1.9*sin(69*u+7*sin(8*v)) + 1.6*sin(141*u+31*v)*sin(116*v-16*u)
             + 1.65*cos(1190*u + 74*v)*sin(698*v+99*u))
    return tuple(p + waves for p in color)


def chest(u, v, rr, x, y):
    light = clamp(.53 + .34*sqrt(max(0, 1-rr)) - .17*u - .14*v)
    cream = exp(-((u+.10+.10*v)/.58)**4)
    cream *= .90 + .07*sin(11*v+7*u)
    ginger = mix((92, 55, 56), (207, 143, 88), light)
    ivory = mix((103, 82, 81), (252, 219, 169), light)
    color = mix(ginger, ivory, cream)
    under_chin = exp(-((v+.27)/.41)**2 - (u/.82)**4)
    return mix(color, (116, 83, 78), .36*under_chin)


def soft_coat(cx, cy, rx, ry, style, count, base=None):
    shader = base or coat
    def fill(u, v, rr, x, y):
        color = shader(u, v, rr, x, y)
        chin = clamp((v-.45)*2.0) if style == 'face' else 0
        feather = clamp((1-rr)*8 + .16)
        return (*color, 1 - chin * (1-feather))
    ellipse(cx, cy, rx, ry, fill)
    for _ in range(count):
        a = rng.uniform(0, TAU)
        r = sqrt(rng.random()) if rng.random() < .77 else rng.uniform(.89, 1.03)
        u, v = cos(a)*r, sin(a)*r
        x, y = cx + rx*u, cy + ry*v
        color = shader(u, v, min(1, r*r), x, y)
        front = sin(23*u + 7*v) * .17
        if style == 'face':
            cheek_flow = .34*exp(-((v-.33)/.28)**2)*u
            direction = atan2(v+.16-cheek_flow, u*.65+front) + rng.uniform(-.30, .30)
            reach = rng.uniform(2.1, 7.3) * (1 + (.56+.46*max(0,v))*r**5)
        else:
            direction = atan2(.67 + v*.32, u*.64 + front) + rng.uniform(-.43, .43)
            reach = rng.uniform(2.2, 9.0)
        shine = rng.uniform(.11, .46)
        tint = (255, 230, 188) if rng.random() < .61 else (70, 40, 47)
        if u < -.42 and r > .83:
            tint = (255, 226, 171)
        ink = mix(color, tint, shine)
        line(x, y, x+cos(direction)*reach, y+sin(direction)*reach,
             rng.uniform(.24, .84), ink, rng.uniform(.28, .71))


def eye(cx, cy, rx, ry, tilt, look):
    def lid(u, v, rr, x, y):
        tint = clamp(.46 + .40*u - .53*v - .28*rr)
        return (*mix((77, 42, 43), (229, 162, 112), tint), .65 + .29*(1-rr))

    def glass(u, v, rr, x, y):
        dx, dy = (u-look)*1.06, v+.045
        r = hypot(dx, dy)
        angle = atan2(dy, dx)
        if r < .80:
            ray = (sin(angle*33 + 7*r) + cos(angle*51 + 20*r)
                   + sin(angle*87-11*r) + .8*sin(angle*119+5*r))
            lamp = clamp(.46+.75*v+.24*u + .112*ray)
            dark = .67*exp(-((r-.775)/.067)**2)
            amber = exp(-((r-.56)/.095)**2)*clamp(1.1*v+.33)
            color = mix((24, 53, 52), (183, 170, 88), lamp)
            color = mix(color, (236, 149, 61), amber*.45)
            color = mix(color, (10, 27, 29), dark)
            pupil = hypot(dx/.49, dy/.66)
            color = mix((7, 13, 17), color, clamp((pupil-1)*14+.5))
        else:
            color = mix((37, 26, 29), (123, 74, 63), clamp(.04 + .57*v))
        upper = exp(-((v+.66)/.27)**2)*.37
        lower = exp(-((v-.91)/.15)**2)*(.24+.15*sin(6*u)**2)
        color = mix(color, (12, 18, 25), upper)
        return mix(color, (231, 176, 127), lower)

    ellipse(cx, cy, rx+8, ry+7, lid, tilt, 8, .33)
    ellipse(cx, cy+1, rx+2.4, ry+2, (57, 29, 33), tilt, 2, .33)
    ellipse(cx, cy+1, rx, ry, glass, tilt, 1.1, .32)
    haze(cx-15, cy-18, 20, 17, (193, 211, 211), .25)
    ellipse(cx-14, cy-19, 9.2, 6.6, (212, 229, 222, .91), tilt-.41, 2.4)
    ellipse(cx-17, cy-20.5, 5.7, 3.4, (255, 247, 225), tilt-.41, 1.6)
    haze(cx+18, cy+15, 8, 7, (249, 175, 71), .32)
    ellipse(cx+18, cy+16, 3.5, 2.45, (252, 209, 124, .78), tilt+.21, 1.2)
    ellipse(cx+21.6, cy+12.2, 1.4, 1.55, (255, 237, 166, .68), 0, 1.0)
    curve([(cx-31,cy+ry*.67), (cx-25,cy+ry*.93),
           (cx-3,cy+ry*.96), (cx+12,cy+ry*.82)], .68, (223, 184, 147), .48)
    for _ in range(96):
        t = rng.uniform(.26, pi-.15)
        x = cx + rx*cos(t) * .96
        y = cy + (ry+4)*sin(t) + tilt*(x-cx)*.67
        reach = rng.uniform(2.2,5.9)
        line(x,y,x+reach*cos(t),y+reach*sin(t),rng.uniform(.22,.56),
             rng.choice([(249,210,161),(191,127,91),(231,179,134)]),rng.uniform(.27,.64))


def muzzle():
    for cx, cy, tilt in [(345, 452, -.28), (430, 455, .25)]:
        def shape(u, v, rr, x, y):
            body = coat((x - 377)/217, (y - 379)/171, .6, x, y)
            light = clamp(.74 - .24*v - .28*u)
            tip = mix((178, 117, 97), (255, 232, 194), light)
            return (*mix(body, tip, .45+.55*(1-rr)), .77*(1-rr)**.49)
        ellipse(cx, cy, 71, 49, shape, tilt)
        for _ in range(440):
            a, r = rng.uniform(0, TAU), sqrt(rng.random())*.93
            x, y = cx+cos(a)*r*63, cy+sin(a)*r*42
            line(x, y, x+(x-383)*.10, y+rng.uniform(2, 6), rng.uniform(.19, .58),
                 rng.choice([(251, 223, 185), (245, 213, 172), (169, 112, 102)]), .35)
    curve([(388,431),(391,444),(390,454),(387,459)], 1.9, (113, 63, 66), .58)
    curve([(387,458),(377,469),(368,469),(359,466)], 1.9, (114, 63, 63), .68)
    curve([(387,458),(398,470),(410,470),(419,466)], 1.9, (112, 60, 65), .68)
    outline = [(388,442),(382,444),(369,430),(365,423),(367,415),(378,414),(388,418),
               (397,415),(408,415),(410,421),(409,430),(394,443),(388,442)]
    silhouette(outline, lambda x, y: mix((226, 149, 143), (107, 49, 64),
                                        clamp((y-417)/27 + (x-390)/120)))
    curve([(369,421),(375,416),(384,420),(390,420)], 1.25, (255, 201, 179), .67)
    for side in (-1, 1):
        for _ in range(29):
            x = 387 + side*rng.uniform(15, 54)
            y = 441 + rng.uniform(-8, 22)
            dab(x,y,rng.uniform(.5,1.6), (117, 68, 67), rng.uniform(.21,.57))
        for j in range(7):
            x = 387 + side * rng.uniform(37,66)
            y = 450 + j*5 + rng.uniform(-3,3)
            reach = rng.uniform(111,176) - j*3
            endy = y - (4-j)*rng.uniform(10,17)
            points = [(x,y),(x+side*reach*.33,y-17+j*2),
                      (x+side*reach*.79,endy-3),(x+side*reach,endy)]
            curve(points, rng.uniform(.57,1.10), (255, 230, 191), rng.uniform(.34,.63))


def ledge():
    silhouette([(0,618),(166,594),(570,638),(768,602),(768,648),(768,717),(768,768),
                (540,768),(162,768),(0,768),(0,730),(0,663),(0,618)],
               lambda x,y: mix((57, 105, 106), (12, 31, 42),
                               clamp(.12+(y-620)/180 + .18*cos(x/190))))
    for _ in range(1600):
        x = rng.randrange(SIZE)
        y = rng.uniform(623, 768)
        shadow = (y-620)/155
        length = rng.uniform(1, 40)
        color = rng.choice([(31, 56, 65), (91, 129, 119), (131, 142, 105), (163, 140, 95)])
        line(x,y,x+length,y+rng.uniform(-1.5,1.5),rng.uniform(.20, .85),color,
             rng.uniform(.05,.26)*(1-shadow*.7))
    for j in range(3):
        curve([(0,628+j*7),(203,598+j*11),(513,661+j*7),(770,617+j*8)],
              .62, (120,156,142), .26)
    haze(616,647,114,34,(246,153,49),.30)
    for _ in range(130):
        x = rng.gauss(612, 39)
        y = rng.gauss(649, 8)
        line(x,y,x+rng.uniform(2,25),y,rng.uniform(.25,.70),(253,194,86), .32)
    for _ in range(45):
        x, y = rng.uniform(10,757), rng.uniform(632,753)
        rx = rng.uniform(1.3,8)
        warm = exp(-((x-620)/100)**2 - ((y-642)/39)**2)
        rim = mix((92,145,150), (255,182,94), warm)
        ellipse(x,y+1,rx*1.37,rx*.35,(17,40,45,.69))
        ellipse(x,y,rx,rx*.31,(*rim,.31))
        ellipse(x-1.2,y-rx*.14,rx*.49,max(.54,rx*.10),(*rim,.78))
        if rx > 5:
            curve([(x-rx*1.5,y+3),(x-rx*.76,y+5),(x+rx*.74,y+5),(x+rx*1.43,y+2)],
                  .48,rim,.32)


def lantern():
    x, y = 622, 476
    haze(x,y,116,124,(240,126,39),.16)
    haze(x,y,60,65,(255,169,58),.37)
    haze(x,y,24,31,(255,200,80),.44)
    ellipse(x-8,y-6,15,4.8,(248,207,129,.49), .55)
    ellipse(x+6,y-9,15,4.4,(255,228,160,.49), -.82)
    ellipse(x,y,7.1,4.9,(255,196,74), -.30)
    ellipse(x+2,y-1,4.3,3.0,(255,249,193), -.30)
    curve([(x-2,y+1),(x-9,y+4),(x-11,y+2),(x-12,y+4)], .72, (172,102,46), .65)
    for side in (-1,1):
        curve([(x-3,y),(x-7,y-4),(x-11,y-4+side*2),(x-14,y-6+side*3)],
              .59, (245,174,87), .66)
    for j in range(21):
        t = rng.uniform(-1,1)
        ax = x+24+44*t
        ay = y-32-29*t-27*t*t+rng.uniform(-8,8)
        radius = rng.uniform(.45,2.0)
        haze(ax, ay, radius*5, radius*5,(246,172,59), .31)
        dab(ax,ay,radius,(255,211,117),rng.uniform(.28,.68))


def render():
    backdrop()
    ear(228, 214, 1)
    ear(531, 202, -1)
    soft_coat(371, 562, 182, 155, 'chest', 4400, chest)
    soft_coat(377, 379, 217, 170, 'face', 15100)
    eye(288, 375, 53, 44, .105, .145)
    eye(461, 369, 57, 47, -.15, .17)
    muzzle()
    ledge()
    haze(292,642,95,21,(10,22,31),.72)
    haze(478,654,94,22,(10,22,31),.78)
    soft_coat(292, 621, 77, 30, 'paw', 1750, chest)
    soft_coat(478, 635, 72, 31, 'paw', 1750, chest)
    for cx, cy in [(292,621),(478,635)]:
        for offset in (-32,-11,12):
            x=cx+offset
            curve([(x,cy+28),(x-3,cy+23),(x-1,cy+19),(x+1,cy+18)],
                  1.55,(111,65,60),.60)
    lantern()


def chunk(label, content):
    body = label + content
    return (struct.pack('>I', len(content)) + body
            + struct.pack('>I', binascii.crc32(body)))


def png():
    # PNG Sub predicts each channel from the previous pixel. This keeps the
    # individual hairs sharp without making the entry exceed the size gate.
    stride = SIZE*3
    rows = []
    for y in range(SIZE):
        row = pixels[y*stride:(y+1)*stride]
        filtered = bytes((a-b) & 255 for a, b in zip(row[3:], row))
        rows.append(b'\x01'+row[:3]+filtered)
    header = struct.pack('>IIBBBBB', SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)
            +chunk(b'IDAT',zlib.compress(b''.join(rows),9))+chunk(b'IEND',b''))


if __name__ == '__main__':
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/output/entry.png')
    output.parent.mkdir(parents=True, exist_ok=True)
    render()
    output.write_bytes(png())
