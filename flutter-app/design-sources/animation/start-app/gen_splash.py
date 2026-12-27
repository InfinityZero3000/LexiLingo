#!/usr/bin/env python3
"""Generates the LexiLingo splash Lottie files. Usage: gen.py <lexilingo-text.png> <outdir>"""
import json, math, re, sys
import numpy as np
from PIL import Image

FR, INTRO, LOOP = 60, 168, 180
OP = INTRO + LOOP
r1 = lambda v: [round(float(x), 1) for x in v]

def col(h): return [round(int(h[i:i+2], 16)/255, 4) for i in (1, 3, 5)] + [1]
# ---------- animation helpers ----------
E = {'io': ((.4, 0), (.6, 1)), 'out': ((.16, .7), (.3, 1)), 'in': ((.7, 0), (.84, .3)), 'lin': ((.3, .3), (.7, .7)), 'sin': ((.37, 0), (.63, 1))}
def K(*ks):
    """(t, value, ease-to-next) keyframes; scalar or list values."""
    out = []
    for n, k in enumerate(ks):
        v = k[1] if isinstance(k[1], (list, tuple)) else [k[1]]
        d = {'t': k[0], 's': [round(float(x), 2) for x in v]}
        if n < len(ks)-1:
            e = k[2] if len(k) > 2 else 'io'
            if e == 'hold': d['h'] = 1
            else:
                o, i = E[e]
                d['o'] = {'x': [o[0]]*len(v), 'y': [o[1]]*len(v)}; d['i'] = {'x': [i[0]]*len(v), 'y': [i[1]]*len(v)}
        out.append(d)
    return {'a': 1, 'k': out}
def KP(*ks):
    """Position keyframes with one shared ease; optional spatial tangents (to, ti)."""
    out = []
    for n, k in enumerate(ks):
        d = {'t': k[0], 's': r1(k[1])}
        if n < len(ks)-1:
            o, i = E[k[2] if len(k) > 2 else 'io']
            d['o'] = {'x': o[0], 'y': o[1]}; d['i'] = {'x': i[0], 'y': i[1]}
            to, ti = (k[3], k[4]) if len(k) > 3 else ([0, 0], [0, 0])
            d['to'], d['ti'] = to, ti
        out.append(d)
    return {'a': 1, 'k': out}
def KPath(*ks):
    out = []
    for n, k in enumerate(ks):
        d = {'t': k[0], 's': [k[1]]}
        if n < len(ks)-1: d['o'] = {'x': .4, 'y': 0}; d['i'] = {'x': .6, 'y': 1}
        out.append(d)
    return {'a': 1, 'k': out}
def S(v): return {'a': 0, 'k': v}
def val(v): return v if isinstance(v, dict) else S(v)
def pop(t, a=100, d=26):
    return K((t, [0, 0], 'out'), (t+d*.42, [a*1.13]*2, 'sin'), (t+d*.72, [a*.96]*2, 'sin'), (t+d, [a, a]))
def ks(a=(0, 0), p=(0, 0), s=(100, 100), r=0, o=100):
    f = lambda v: v if isinstance(v, dict) else S(list(v) if isinstance(v, (tuple, list)) else v)
    return {'a': f(a), 'p': f(p), 's': f(s), 'r': f(r), 'o': f(o)}
def loop(amp, base=0, n=1, phase=0):
    """Seamless sine over the idle loop, `n` cycles, starting and ending at base."""
    h = LOOP/(2*n); out = [(INTRO, base, 'sin')]
    q = h/2
    for c in range(n):
        s = INTRO+c*2*h
        out += [(s+q, base+amp, 'sin'), (s+3*q, base-amp, 'sin')]
    return out+[(OP, base)]
# ---------- shapes ----------
def path(spec, closed=True, t=.36):
    """'x,y x,y* …' -> smooth bezier; * marks a corner."""
    pts, cor = [], []
    for w in spec.split():
        c = w.endswith('*'); x, y = w.rstrip('*').split(',')
        pts.append((float(x), float(y))); cor.append(c)
    n = len(pts); I, O = [], []
    for k in range(n):
        p = pts[k]; a, b = pts[(k-1) % n], pts[(k+1) % n]
        if cor[k] or (not closed and k in (0, n-1)): I.append([0, 0]); O.append([0, 0]); continue
        dx, dy = b[0]-a[0], b[1]-a[1]; L = math.hypot(dx, dy) or 1
        la, lb = math.dist(p, a), math.dist(p, b)
        I.append(r1((-dx/L*la*t, -dy/L*la*t))); O.append(r1((dx/L*lb*t, dy/L*lb*t)))
    return {'c': closed, 'v': [r1(p) for p in pts], 'i': I, 'o': O}
def sh(p): return {'ty': 'sh', 'ks': p if 'a' in p else S(p)}
def P(spec, closed=True): return sh(path(spec, closed))
def el(x, y, w, h=None): return {'ty': 'el', 'd': 1, 'p': S([x, y]), 's': val(w) if isinstance(w, dict) else S([w, h or w])}
def rc(x, y, w, h, r): return {'ty': 'rc', 'd': 1, 'p': S([x, y]), 's': S([w, h]), 'r': S(r)}
def stops(cs):
    k = []
    for o, c in cs: k += [o]+col(c)[:3]
    al = []
    if any(len(c) > 7 for _, c in cs):
        for o, c in cs: al += [o, round(int(c[7:9] or 'ff', 16)/255, 3)]
    return {'p': len(cs), 'k': S(k+al)}
def paint(f, o=100):
    if isinstance(f, str): return {'ty': 'fl', 'c': S(col(f)), 'o': val(o), 'r': 1}
    a, b, cs = f[:3]
    return {'ty': 'gf', 'o': val(o), 'r': 1, 'g': stops(cs), 's': S(list(a)), 'e': S(list(b)), 't': f[3] if len(f) > 3 else 1}
def st(c, w, o=100): return {'ty': 'st', 'c': S(col(c)), 'o': val(o), 'w': val(w), 'lc': 2, 'lj': 2}
def G(items, *paints, nm='g', **t):
    if not isinstance(items, list): items = [items]
    return {'ty': 'gr', 'nm': nm, 'it': items+list(paints)+[{'ty': 'tr', **ks(**t)}]}
def F(spec, f, o=100, nm='g'): return G(P(spec), paint(f, o), nm=nm)
def L(spec, c, w, o=100, nm='line'): return G(P(spec, False), st(c, w, o), nm=nm)

class Comp:
    def __init__(self): self.layers = []; self.n = 0
    def add(self, nm, shapes=None, parent=None, ip=0, op=OP, **t):
        """Layers are added back to front; shapes likewise."""
        self.n += 1
        l = {'ddd': 0, 'ind': self.n, 'nm': nm, 'ip': ip, 'op': op, 'st': 0, 'sr': 1, 'bm': 0, 'ty': 4 if shapes else 3, 'ks': ks(**t)}
        if shapes: l['shapes'] = shapes[::-1]
        if parent: l['parent'] = parent
        self.layers.insert(0, l); return self.n
# ---------- mascot, drawn in the 1024 px space of design-sources/logo ----------
JOY = (112, 158)
def mascot():
    c = Comp()
    body = c.add('body', a=(500, 1000), p=(500, 1000), s=K((0, [100, 100]), (60, [100, 100]), (68, [102, 97], 'sin'), (80, [99, 102], 'sin'), (92, [100, 100], 'sin'), (INTRO, [100, 100], 'sin'), (INTRO+45, [99.4, 101.2], 'sin'), (INTRO+90, [100, 100], 'sin'), (INTRO+135, [99.4, 101.2], 'sin'), (OP, [100, 100])))
    # head follows the star with its gaze, lands a beat after the body
    head = c.add('head', parent=body, a=(500, 690), p=KP((0, [500, 690]), (56, [500, 676], 'sin'), (66, [500, 704], 'sin'), (80, [500, 687], 'sin'), (94, [500, 690], 'sin'), (JOY[0], [500, 690], 'sin'), (JOY[0]+7, [500, 702], 'sin'), (JOY[0]+18, [500, 684], 'sin'), (JOY[0]+32, [500, 690], 'sin'), (INTRO, [500, 690], 'sin'), (INTRO+45, [500, 685], 'sin'), (INTRO+90, [500, 690], 'sin'), (INTRO+135, [500, 685], 'sin'), (OP, [500, 690])),
        r=K((0, -9), (48, -9), (66, -4, 'sin'), (84, -4, 'sin'), (JOY[0]-2, 5, 'sin'), (JOY[0]+18, -4, 'sin'), (INTRO, 0, 'sin'), *loop(2.4)[1:]))
    wing = lambda s: K((0, 10*s), (58, 10*s, 'sin'), (72, -4*s, 'sin'), (86, 2*s, 'sin'), (98, 0, 'sin'), (JOY[0], 0, 'sin'), (JOY[0]+9, 9*s, 'sin'), (JOY[0]+18, 0, 'sin'), (JOY[0]+27, 7*s, 'sin'), (JOY[0]+38, 0, 'sin'), (INTRO, 0, 'sin'), (INTRO+45, 1.4*s, 'sin'), (INTRO+90, 0, 'sin'), (INTRO+135, 1.4*s, 'sin'), (OP, 0))
    c.add('wing R', [
        F('690,640* 730,660 765,700 788,760 792,820 780,880 750,960 705,1040* 640,1040* 640,700*', ((730, 650), (760, 1000), [(0, '#9AE8A0'), (.4, '#6BC9A0'), (1, '#6FA9DE')])),
        F('690,660* 750,712 775,760 788,830 778,890 750,960 705,1040 640,1040* 640,700*', ((740, 690), (720, 1000), [(0, '#52C27A'), (.35, '#35A5B8'), (1, '#4B8FD6')])),
        F('700,690* 740,740 762,800 764,860 745,930 700,1040* 640,1040* 640,700*', ((740, 700), (720, 1000), [(0, '#1C68AE'), (1, '#2F87C0')])),
    ], parent=body, a=(690, 700), p=(690, 700), r=wing(-1))
    # crest feathers: same swing, each a few frames later than the one above
    crest = [
        ('252,182* 262,208 282,224 306,232* 345,290* 330,330* 272,306* 246,274 236,238 241,205', '252,182* 262,208 282,224 306,232* 318,280* 285,270 262,248 250,222 249,200', (310, 290)),
        ('207,269* 220,285 240,300 269,305* 320,340* 290,380* 244,368* 222,345 205,310 203,290', '207,269* 220,285 240,300 269,305* 280,345* 240,335 215,310 206,290', (290, 350)),
        ('193,382* 210,388 232,389* 280,420* 250,445* 225,435* 205,415', None, (265, 420))]
    for n, (d, l, piv) in reversed(list(enumerate(crest))):
        q = n*3
        c.add(f'crest {n+1}', [F(d, ((240, 180), (260, 430), [(0, '#1B9FB2'), (1, '#1689A4')]))]+([F(l, ((230, 190), (300, 340), [(0, '#3FCFAE'), (1, '#23B0B0')]))] if l else []),
              parent=head, a=piv, p=piv, r=K((0, -22), (54+q, -22, 'sin'), (68+q, 16, 'sin'), (80+q, -8, 'sin'), (92+q, 0, 'sin'), (JOY[0]+q, 0, 'sin'), (JOY[0]+8+q, -12, 'sin'), (JOY[0]+20+q, 9, 'sin'), (JOY[0]+32+q, 0, 'sin'), (INTRO, 0, 'sin'), (INTRO+20+q, 5, 'sin'), (INTRO+65+q, -3, 'sin'), (INTRO+110+q, 5, 'sin'), (INTRO+150+q, -2, 'sin'), (OP, 0)))
    c.add('chest', [
        F('430,660* 665,660* 715,694* 735,740 748,790 751,845 735,900 715,960 680,1040* 280,1040* 340,960 390,880 390,820 390,760 400,690*', ((560, 690), (520, 1010), [(0, '#FCC83C'), (1, '#F9991F')])),
        F('712,700* 735,770 750,840 748,855 735,843* 735,900 712,970 680,1040* 660,1040* 705,950 717,880 715,800', '#FDE17A'),
        F('545,748 526,765 523,790 530,820 550,836 562,830 568,813* 572,845 590,870 602,860 604,846* 612,885 640,907 665,890 680,830* 684,850 694,857 703,845 706,800 690,765 650,750 590,742', ((600, 740), (640, 910), [(0, '#FCCB45'), (1, '#FEE071')])),
        F('440,690* 455,730 470,790 475,860 455,930 410,1040* 280,1040* 340,960 390,880 390,820 390,760', '#EC8625'),
        F('425,720* 462,680* 472,700 500,726 533,736 555,724 558,707* 600,745 650,759 680,745 687,708* 705,718 723,719* 712,692* 660,660* 425,660*', '#F29423'),
    ], parent=body)
    c.add('cup R', [
        F('740,325* 775,350 795,385 804,425 800,465 780,498* 735,480* 725,380*', '#2E3350'),
        F('755,338* 778,352 797,385 804,425 800,465 780,498* 787,450 780,395', ((770, 340), (795, 490), [(0, '#7A7B94'), (1, '#45465F')])),
        F('776,363 790,380 797,412 791,417 783,398', '#A5A6BE', 80)], parent=head)
    c.add('head shape', [
        F('330,262* 365,243 420,238 482,237* 560,320* 560,690* 340,740* 230,720* 262,640 293,603* 275,604 259,599* 276,580 285,540 287,520* 290,400*', ((420, 240), (330, 680), [(0, '#22A9B2'), (1, '#0F87A6')])),
        F('423,218* 470,203 515,196 570,202 620,220* 680,250 716,300 735,360 733,420* 690,540* 693,600 702,640 727,684* 726,693 712,694 690,682* 684,705 672,728 650,735 610,725 575,705 552,679* 548,700 535,714 515,712 485,695 462,658* 455,690 430,705 400,660* 392,635 386,610* 372,580 360,565* 392,545 380,520* 362,345* 385,315 412,297* 375,297* 388,280 430,252 482,237* 455,228', ((520, 200), (560, 730), [(0, '#38C9A8'), (.3, '#27BDB1'), (.62, '#4DC690'), (.8, '#2FBBA8'), (1, '#22B3BA')])),
        F('342,572* 330,595 331,612 340,614 354,603* 350,625 353,636 368,630 385,610* 380,590 365,575', '#22AFB0', 75),
        F('530,292* 580,305 620,330 660,341 700,330 706,300 690,270 640,235 590,216 530,212', '#5BD8A0', 50),
        F('423,218* 470,203 515,196 570,202 618,222 637,236* 640,256* 610,232 565,213 510,208 460,212', ((430, 210), (640, 230), [(0, '#5AD3AE'), (1, '#A3E99B')])),
        F('616,211* 640,223 680,247 712,285 730,330 735,362 733,376* 722,374* 722,340 708,300 675,262 638,234* 641,256* 627,234', '#9FE897'),
        G(el(0, 0, 24, 33), paint('#93E9A9'), p=(663, 277), r=-22),
        L('352,565 400,605 475,623', '#1C9DAB', 15, 65), G(el(505, 626, 68, 46), paint('#1C9DAB', 65)),
        F('565,520* 570,560 592,600 622,640 640,649 670,649 692,640* 690,590* 700,560* 640,500*', ((570, 600), (695, 610), [(0, '#138DA9'), (1, '#2FB4A2')]), 85),
        G(el(502, 423, 206, 216), paint(((400, 440), (600, 380), [(0, '#FFC76B'), (1, '#FCE8BC')])), nm='face'),
    ], parent=head)
    c.add('brow', [F('466,308* 480,292 505,281 528,281 535,292 528,301 505,302 485,308', '#1B5B75')], parent=head, a=(500, 296),
          p=KP((0, [500, 296]), (58, [500, 296], 'sin'), (68, [500, 284], 'sin'), (JOY[0]-4, [500, 287], 'sin'), (JOY[0]+4, [500, 280], 'sin'), (JOY[1], [500, 280], 'sin'), (JOY[1]+8, [500, 296]), (OP, [500, 296])))
    # eye: closed on the way up, tracks the star, squints with joy, blinks twice in the loop
    sq = lambda t: [(t, [100, 100], 'in'), (t+5, [104, 6], 'out'), (t+12, [100, 100])]
    lid = K((0, [104, 6], 'hold'), (62, [104, 6], 'out'), (70, [104, 108], 'sin'), (76, [100, 100]), (JOY[0]-2, [100, 100], 'in'), (JOY[0]+3, [104, 6], 'hold'), (JOY[1]-4, [104, 6], 'out'), (JOY[1]+4, [100, 100]), *sq(INTRO+62), *sq(INTRO+76), (OP, [100, 100]))
    vis = K((0, 0, 'hold'), (62, 100, 'hold'), (JOY[0]+3, 0, 'hold'), (JOY[1]-4, 100, 'hold'), (OP, 100))
    eye = c.add('eye', [G(el(500, 405, 118, 125), paint('#071029')), G(el(504, 412, 108, 112), paint(((500, 356), (500, 400), [(0, '#CDEBFA'), (1, '#FFFFFF')])))], parent=head, a=(502, 444), p=(502, 444), s=lid, o=vis)
    c.add('iris', [G(el(507, 411, 87, 91), paint(((500, 366), (510, 456), [(0, '#3F2830'), (1, '#8A6244')]))), G(el(505, 413, 59, 65), paint(((500, 380), (505, 446), [(0, '#04102B'), (1, '#10304A')]))), G(el(490, 391, 27), paint('#FFFFFF')), G(el(525, 433, 12), paint('#FFFFFF'))],
          parent=eye, o=vis, p=KP((0, [-2, -8]), (66, [-2, -9], 'sin'), (80, [4, -9], 'sin'), (94, [6, 0], 'sin'), (JOY[0]-2, [0, 9], 'sin'), (JOY[1]-4, [0, 0], 'sin'), (INTRO+88, [0, 0], 'sin'), (INTRO+98, [6, 0], 'sin'), (INTRO+140, [6, 0], 'sin'), (INTRO+152, [0, 0]), (OP, [0, 0])))
    c.add('cheek', [F('441,451* 460,446 480,444 510,448 535,461 541,469* 562,465* 566,500* 540,515* 440,510* 425,455*', ((400, 440), (600, 380), [(0, '#FFC76B'), (1, '#FCE8BC')])),
                    F('441,450* 460,443 480,441 510,446 532,458 541,469* 520,459 490,451 460,450', '#EC8B22')], parent=head)
    arc = L('444,440 464,406 502,391 540,406 558,440', '#071029', 14)
    c.add('eye joy', [arc], parent=head, o=K((0, 100, 'hold'), (62, 0, 'hold'), (JOY[0]+3, 100, 'hold'), (JOY[1]-4, 0, 'hold'), (OP, 0)))
    # beak: opens to greet, then chirps in the loop
    jr = K((0, 0), (JOY[0], 0, 'sin'), (JOY[0]+8, 25, 'sin'), (JOY[0]+17, 17, 'sin'), (JOY[0]+26, 25, 'sin'), (JOY[0]+40, 0, 'sin'), (OP, 0))
    jaw = dict(parent=head, a=(580, 500), p=(580, 500), r=jr)
    c.add('mouth', [F('575,492* 600,512 640,534 697,540* 690,576 670,608* 620,600 590,545', '#3A1230'), G(el(0, 0, 50, 38), paint('#F0633C', K((JOY[0]+4, 0), (JOY[0]+7, 100), (JOY[0]+30, 100), (JOY[0]+33, 0))), p=(656, 577), r=50)], parent=head, o=K((0, 0, 'hold'), (JOY[0], 100, 'hold'), (JOY[0]+40, 0, 'hold'), (OP, 0)))
    c.add('beak low', [
        F('563,496* 562,520 570,555 585,580 610,595 645,602 680,592 708,562* 700,548 680,536 640,538 600,514 580,488*', ((620, 490), (650, 602), [(0, '#524A63'), (1, '#6A6078')])),
        F('585,580 610,595 645,602 680,592 708,562* 702,555* 670,582 635,589 605,583', '#7E7590', 70)], **jaw)
    c.add('beak up', [
        F('604,428* 615,395 635,370 660,358 685,355 720,366 750,395 772,440 780,490 772,540 755,575 735,600 723,605 717,598* 716,580 710,562 700,545 690,533 670,530 640,532 620,526 600,510 588,494 578,488* 570,500 560,498 559,490 563,480 580,470 592,455', ((670, 355), (700, 600), [(0, '#8C8DA6'), (.5, '#74758E'), (1, '#55566F')])),
        F('670,355* 685,355 720,366 750,395 772,440 780,490 772,540 755,575 735,600 723,605* 745,570 762,520 767,480 757,430 735,385 710,364', ((700, 355), (770, 560), [(0, '#B4B6CF'), (1, '#8586A0')])),
        F('642,410* 645,396 655,386 665,385 667,392 658,402', '#11163A'),
        F('693,391 706,387 722,395 738,420 747,445 740,450 720,435 700,415', '#C3C6DB', 60), G(el(744, 468, 13, 18), paint('#C3C6DB', 60)),
        L('582,494 600,514 640,536 680,534 700,547 713,566', '#050C2E', 10), L('572,499 581,489 594,483', '#050C2E', 7)], parent=head)
    c.add('headset', [
        F('303,254* 338,262* 325,302* 288,302*', '#33344F'),
        F('302,245* 312,225 345,185 400,150 455,130 515,123 575,130 640,155 695,197 735,260 752,310 759,340* 735,378* 727,345 715,310 690,255 650,210 600,180 550,167 515,165 470,170 420,192 385,220 360,250 340,262 320,257', '#2A3150'),
        F('302,245 312,225 345,185 400,150 455,130 515,123 575,130 640,155 695,197 735,260 752,310 759,340* 744,332* 736,300 713,245 668,195 610,160 560,147 515,144 460,153 410,178 375,210 355,240 335,256 312,255', ((320, 250), (750, 250), [(0, '#4C4B63'), (.4, '#62627C'), (1, '#3C405C')])),
        F('350,182* 400,150 455,130 515,123 575,130 640,155 700,203* 640,166 575,140 520,132 460,139 400,159', '#9091AA'),
        F('328,326* 365,333 390,365 405,410 404,460 390,500 365,530 330,543 300,540 275,526*', ((330, 430), (405, 430), [(0, '#1E2742'), (.45, '#2A304B'), (1, '#4C4A62')])),
        F('271,305* 278,298 300,296 322,299 332,312 331,330 332,352 350,375 362,410 363,445 352,490 335,520 305,533 270,525 240,495 227,455 226,420 235,385 252,362 266,344', ((280, 296), (300, 533), [(0, '#83859C'), (.5, '#62637B'), (1, '#4A4A62')])),
        F('322,299 332,312 331,330 332,352 350,375 356,415 352,434 343,432 338,400 320,362 316,340 319,315', '#B1B3C8', 75),
        G(el(274, 435, 101, 145), paint('#2B3350')),
        G(el(275, 435, 82, 127), paint(((260, 372), (285, 498), [(0, '#A4A6BC'), (.6, '#6D6F87'), (1, '#50546C')]))),
        G(el(276, 440, 68, 116), paint(((265, 382), (285, 498), [(0, '#83859D'), (1, '#454F68')]))),
        L('327,504 342,535 380,573 430,592 482,597', '#4B475E', 16),
        G(rc(511, 595, 73, 46, 21), paint('#1D2340')), G(rc(511, 588, 71, 30, 15), paint(((511, 573), (511, 603), [(0, '#5A5C76'), (1, '#33354F')]))), G(rc(521, 582, 27, 9, 4.5), paint('#A5A7BE', 85))], parent=head)
    c.add('wing L', [
        F('255,690* 180,800 140,870 105,935 105,950 120,951 140,938* 110,1000 100,1040* 320,1040* 400,960 440,890 462,810*', ((110, 960), (430, 860), [(0, '#A9C3EA'), (.5, '#74B2E6'), (1, '#3C90D8')])),
        F('184,893* 165,945 135,1000 118,1040* 95,1040* 108,998 140,935', '#4FA0B8'), F('262,914* 238,975 205,1040* 160,1040* 215,975', '#3C86BC'), F('366,900* 345,960 312,1040* 262,1040* 320,970', '#1D6CAC'),
        F('168,810 170,840 190,851 216,838* 202,870 205,905 225,916 250,908 286,885* 275,920 290,945 320,948 345,930 368,900* 370,930 390,938 420,915 450,870 462,810* 300,740*', '#3A83C8', 80),
        F('345,645 300,655 250,685 205,735 175,790 171,812* 400,820* 435,880* 455,840 464,790 458,745 435,690 395,655', ((200, 760), (440, 690), [(0, '#5CCBB4'), (.6, '#9BE79A'), (1, '#86DDB0')])),
        F('345,669 290,680 240,705 200,745 175,795 173,822 185,832 208,826 246,800* 216,860 216,890 240,898 270,888 317,838* 292,895 291,920 308,929 340,915 370,880 399,832* 382,880 380,910 392,919 415,908 440,870 450,820 448,770 435,725 410,690 380,673', ((390, 690), (240, 890), [(0, '#66C65E'), (.45, '#48BF8C'), (1, '#1FB1B8')])),
        F('305,739* 280,765 250,777 239,768 242,750 270,720 300,705 330,710', '#84D078'), F('364,770* 340,800 310,821 290,822 281,810 283,785 305,739* 340,730', '#7BCD7A'), F('400,795* 385,825 365,838 352,835 350,815 364,770* 400,760', '#5FC57F')],
        parent=body, a=(390, 690), p=(390, 690), r=wing(1))
    return c.layers
# ---------- wordmark, traced from assets/out-app/lexilingo-text.png ----------
def wordmark(png):
    import potrace
    from scipy import ndimage
    a = np.array(Image.open(png).convert('RGBA'))
    m = np.pad(a[..., 3] > 127, 2)
    lab, n = ndimage.label(m); out = []
    for k in range(1, n+1):
        b = lab == k
        if b.sum() < 800: continue
        yy, xx = np.where(b); rgb = np.median(np.pad(a, ((2, 2), (2, 2), (0, 0)))[b][:, :3], 0)
        H = b.shape[0]; shapes = []
        for cur in potrace.Bitmap(~b).trace(turdsize=60, alphamax=1.2, opttolerance=1.2):
            s0 = cur.start_point; V = [(s0.x, s0.y)]; O = []; I = [None]
            for sg in cur.segments:
                p = V[-1]
                if sg.is_corner: O.append((0, 0)); V.append((sg.c.x, sg.c.y)); I.append((0, 0)); O.append((0, 0)); I.append((0, 0))
                else: O.append((sg.c1.x-p[0], sg.c1.y-p[1])); I.append((sg.c2.x-sg.end_point.x, sg.c2.y-sg.end_point.y))
                V.append((sg.end_point.x, sg.end_point.y))
            I[0] = I.pop(); V.pop()
            shapes.append((V, I, O))
        out.append({'x0': xx.min(), 'x1': xx.max(), 'y0': yy.min(), 'y1': yy.max(), 'rgb': rgb, 'sh': shapes})
    return sorted(out, key=lambda d: d['x0'])
# ---------- stage ----------
def build(W, H, cx, cy, scale, png):
    c = Comp(); far = 2*math.hypot(max(cx, W-cx), max(cy, H-cy))+40
    sky = ((W*.25, 0), (W*.8, H), [(0, '#5BB6FF'), (.45, '#62D0FF'), (1, '#4BF3FA')])
    X = lambda x, y: (round(cx+x*scale, 1), round(cy+y*scale, 1))
    grow = lambda t, d: K((t, [0, 0], 'in'), (t+d, [far, far]), (OP, [far, far]))
    c.add('sky edge', [G(el(cx, cy, grow(8, 25)), paint('#C9F1FF'))], ip=8, op=60)
    c.add('sky', [G(el(cx, cy, grow(12, 28)), paint(sky))], ip=12)
    stage = c.add('stage', p=(cx, cy), s=(100*scale, 100*scale))
    glow = K((36, 0), (64, 100, 'sin'), (INTRO, 100, 'sin'), (INTRO+45, 65, 'sin'), (INTRO+90, 100, 'sin'), (INTRO+135, 65, 'sin'), (OP, 100))
    c.add('glow', [G(el(0, 0, 1000), paint(((0, 0), (500, 0), [(0, '#FFFFFFD0'), (.7, '#E4FAFF99'), (1, '#BFF2FF00')], 2)))], parent=stage, ip=36, o=glow)
    # sound rings from the headset
    R = 352
    def ring(t, d, nm): c.add(nm, [G(el(0, 0, K((t, [2*R, 2*R], 'out'), (t+d, [2*R*1.42]*2))), st('#FFFFFF', K((t, 12), (t+d, 2)), K((t, 0, 'lin'), (t+8, 70, 'lin'), (t+d, 0))))], parent=stage, ip=t, op=t+d)
    ring(JOY[0], 40, 'ring hi 1'); ring(JOY[0]+12, 40, 'ring hi 2')
    for k in range(2): ring(INTRO+LOOP//2*k, 80, f'ring loop {k+1}')
    c.add('disc', [G(el(0, 0, 2*R), paint(((0, -R), (0, R), [(0, '#F4FDFF'), (1, '#CBEFFC')])))], parent=stage, ip=34, s=pop(34, d=30))
    # Lexi rises out of the disc: bust clipped by its lower half, head free above
    ms = .88; mc = (495, 560)
    q = 400*.5523
    clip = {'c': True, 'v': [[mc[0]-400, -200], [mc[0]+400, -200], [mc[0]+400, 560], [mc[0], 960], [mc[0]-400, 560]], 'i': [[0, 0], [0, 0], [0, 0], [q, 0], [0, q]], 'o': [[0, 0], [0, 0], [0, q], [-q, 0], [0, 0]]}
    # clip lives on a holder comp so that it stays still while Lexi moves
    rise = KP((44, [495, 1500], 'out'), (62, [495, 530], 'sin'), (74, [495, 572], 'sin'), (86, [495, 560]))
    assets = [{'id': 'lexi', 'nm': 'Lexi', 'fr': FR, 'layers': mascot()},
              {'id': 'bust', 'nm': 'Bust', 'fr': FR, 'layers': [{'ddd': 0, 'ind': 1, 'ty': 0, 'nm': 'Lexi', 'refId': 'lexi', 'w': 1024, 'h': 1040, 'ip': 44, 'op': OP, 'st': 0, 'sr': 1, 'bm': 0, 'ks': ks(a=mc, p=rise)}]}]
    c.n += 1
    c.layers.insert(0, {'ddd': 0, 'ind': c.n, 'ty': 0, 'nm': 'Lexi in disc', 'refId': 'bust', 'parent': stage, 'w': 1024, 'h': 1040, 'ip': 44, 'op': OP, 'st': 0, 'sr': 1, 'bm': 0,
        'hasMask': True, 'masksProperties': [{'inv': False, 'mode': 'a', 'pt': S(clip), 'o': S(100), 'x': S(0)}], 'ks': ks(a=mc, s=(100*ms, 100*ms))})
    # wordmark
    word = wordmark(png); x0, x1 = word[0]['x0'], word[-1]['x1']; k = 760/(x1-x0); wy = 545
    base = max(w['y1'] for w in word if w['x1'] < 1000)
    MX = lambda x: (x-(x0+x1)/2)*k; MY = lambda y: wy+(y-base)*k
    star = next(w for w in word if w['rgb'][0] > 200 and w['rgb'][2] < 120)
    letters = [w for w in word if w is not star]
    dot = min(letters, key=lambda w: w['y1']); stem = min((w for w in letters if w is not dot), key=lambda w: abs(w['x0']-dot['x0']))
    letters.remove(dot); stem['sh'] = stem['sh']+dot['sh']
    sx, sy = MX((star['x0']+star['x1'])/2), MY((star['y0']+star['y1'])/2); sr = (star['x1']-star['x0'])/2*k
    V, I, O = star['sh'][0]; q0 = 44/((star['x1']-star['x0'])/2); mx, my = (star['x0']+star['x1'])/2, (star['y0']+star['y1'])/2
    star44 = {'c': True, 'v': [r1(((x-mx)*q0, (y-my)*q0)) for x, y in V], 'i': [r1((x*q0, y*q0)) for x, y in I], 'o': [r1((x*q0, y*q0)) for x, y in O]}
    li = min(letters, key=lambda w: abs((w['x0']+w['x1'])/2-(star['x0']+star['x1'])/2))
    for n, w in enumerate(letters):
        ax, ay = MX((w['x0']+w['x1'])/2), MY(base); t = 68+n*4
        sc = [(t, [40, 0], 'out'), (t+10, [94, 118], 'sin'), (t+18, [104, 93], 'sin'), (t+26, [100, 100])]
        if w is li: sc += [(JOY[0]-1, [100, 100], 'out'), (JOY[0]+5, [116, 74], 'sin'), (JOY[0]+13, [94, 112], 'sin'), (JOY[0]+22, [100, 100])]
        off = 0 if w is li else abs(n-letters.index(li))*2
        hop = KP((0, [ax, ay]), (JOY[0]+2+off, [ax, ay], 'out'), (JOY[0]+9+off, [ax, ay-(0 if w is li else 14)], 'in'), (JOY[0]+17+off, [ax, ay]), (OP, [ax, ay]))
        shapes = [sh({'c': True, 'v': [r1((MX(x), MY(y))) for x, y in V], 'i': [r1((x*k, y*k)) for x, y in I], 'o': [r1((x*k, y*k)) for x, y in O]}) for V, I, O in w['sh']]
        c.add(f"letter {'LexiLingo'[n]}{n+1}", [G(shapes, paint('#00174F' if n < 4 else '#FFFFFF'))], parent=stage, ip=t, a=(ax, ay), p=hop, s=K(*sc))
    # speech bubble: "Hi!" in the intro, typing dots while the app is still loading
    bx, by, tail = 318, -372, (236, -262)
    bub = lambda: [rc(0, 0, 184, 120, 54), P('-52,30* 4,56* -28,72 -62,96* -52,72')]
    t = JOY[0]+6
    b = c.add('bubble', [G(bub(), paint('#0D5FC4', 16), p=(0, 9)), G(bub(), paint('#FFFFFF'))], parent=stage, ip=t, a=(-58, 96), p=KP((t, [bx-58, by+96]), (INTRO, [bx-58, by+96], 'sin'), (INTRO+45, [bx-58, by+90], 'sin'), (INTRO+90, [bx-58, by+96], 'sin'), (INTRO+135, [bx-58, by+90], 'sin'), (OP, [bx-58, by+96])), s=pop(t, d=22), r=K((t, -16, 'out'), (t+16, 0), (OP, 0)))
    hi = [G([P('-46,-26 -46,26', False), P('-12,-26 -12,26', False), P('-46,0 -12,0', False)], st('#137FEC', 14)), G(P('14,-4 14,26', False), st('#137FEC', 14)), G(el(14, -26, 15), paint('#137FEC')), G(P('44,-26 44,6', False), st('#FFB81F', 14)), G(el(44, 26, 15), paint('#FFB81F'))]
    out = INTRO-10
    c.add('Hi!', hi, parent=b, ip=t, op=out+6, s=K((t, [100, 100]), (out, [100, 100], 'in'), (out+6, [0, 0])))
    for n in range(3):
        d0 = INTRO; ck = [(0, [-38+38*n, 0])]
        for m in range(3): s0 = d0+60*m+n*7; ck += [(s0, [-38+38*n, 0], 'out'), (s0+9, [-38+38*n, -17], 'in'), (s0+18, [-38+38*n, 0])]
        ck.append((OP, [-38+38*n, 0]))
        c.add(f'dot {n+1}', [G(el(0, 0, 23), paint(['#137FEC', '#22B3BA', '#FFB81F'][n]))], parent=b, ip=out+4, p=KP(*ck), s=pop(out+4, d=6))
    # star: opens the sky, arcs over Lexi, lands as the dot of the second i
    a = JOY[0]
    pts = path(f'0,-490 320,-450 430,-120 {sx+150:.0f},330 {sx:.0f},{sy:.0f}', False)
    # time each leg by its length so that the star accelerates smoothly on one curve
    def bez(p0, c0, c1, p1, n=24):
        u = np.linspace(0, 1, n)[:, None]; return (1-u)**3*p0+3*(1-u)**2*u*c0+3*(1-u)*u*u*c1+u**3*p1
    V = np.array(pts['v'], float); O = np.array(pts['o'], float); I = np.array(pts['i'], float)
    curve = np.vstack([bez(V[j], V[j]+O[j], V[j+1]+I[j+1], V[j+1]) for j in range(4)])
    cum = np.r_[0, np.cumsum(np.hypot(*np.diff(curve, axis=0).T))]; cum /= cum[-1]
    fly = []
    for f in range(74, a+1, 4 if (a-74) % 4 == 0 else 2):
        u = (f-74)/(a-74); u = u**1.9
        fly.append((f, [np.interp(u, cum, curve[:, 0]), np.interp(u, cum, curve[:, 1])], 'lin'))
    if fly[-1][0] != a: fly.append((a, [sx, sy], 'lin'))
    prog = lambda f: 100*max(0, min(1, (f-74)/(a-74)))**1.9
    fr = [x[0] for x in fly]
    c.add('star trail', [G(sh(pts), {'ty': 'tm', 's': K(*[(f, prog(f-9), 'lin') for f in fr], (a+9, 100)), 'e': K(*[(f, prog(f), 'lin') for f in fr]), 'o': S(0), 'm': 1}, st('#FFE27A', 12))], parent=stage, ip=78, op=a+9, o=K((78, 0), (84, 70), (a, 80), (a+9, 0)))
    pos = [(0, [0, 0]), (14, [0, 0], 'sin'), (20, [0, 30], 'out'), (46, [0, -520], 'sin'), (62, [0, -490], 'sin')]+fly
    f = sr/44*100
    c.add('star', [G(sh(star44), paint('#FFD02B'))], parent=stage, p=KP(*pos), r=K((0, -120, 'out'), (18, 0, 'sin'), (46, 90, 'sin'), (74, 90, 'in'), (a, 360), (INTRO, 360, 'sin'), (INTRO+45, 378, 'sin'), (INTRO+135, 342, 'sin'), (OP, 360)),
          s=K((0, [0, 0], 'out'), (8, [240, 240], 'sin'), (14, [210, 210], 'sin'), (20, [245, 170], 'out'), (28, [140, 190], 'sin'), (46, [160, 160], 'sin'), (74, [160, 160], 'in'), (a, [f, f], 'out'), (a+5, [f*1.5, f*1.5], 'sin'), (a+14, [f*.92]*2, 'sin'), (a+22, [f, f]), (INTRO, [f, f], 'sin'), (INTRO+45, [f*1.14]*2, 'sin'), (INTRO+90, [f, f], 'sin'), (INTRO+135, [f*1.14]*2, 'sin'), (OP, [f, f])))
    rays = []
    for n in range(8):
        an = math.radians(n*45+22.5); d = lambda q: f'{sx+math.cos(an)*q:.1f},{sy+math.sin(an)*q:.1f}'
        g = G(P(d(34)+' '+d(76), False), {'ty': 'tm', 's': K((a+4, 0, 'out'), (a+20, 100)), 'e': K((a, 0, 'out'), (a+14, 100)), 'o': S(0), 'm': 1}, st('#FFE27A' if n % 2 else '#FFFFFF', 7)); rays.append(g)
    c.add('star burst', rays, parent=stage, ip=a, op=a+21)
    return {'v': '5.7.4', 'fr': FR, 'ip': 0, 'op': OP, 'w': W, 'h': H, 'nm': 'LexiLingo splash', 'ddd': 0, 'assets': assets, 'layers': c.layers,
            'markers': [{'tm': 0, 'cm': 'intro', 'dr': INTRO}, {'tm': INTRO, 'cm': 'idle', 'dr': LOOP}]}

if __name__ == '__main__':
    png, out = sys.argv[1:3]
    for nm, a in {'splash-mobile': (1080, 1920, 540, 850, 1), 'splash-desktop': (1920, 1080, 960, 478, .72)}.items():
        s = json.dumps(build(*a, png), separators=(',', ':'), ensure_ascii=False); s = re.sub(r'(?<=\d)\.0(?=[,\]}])', '', s)
        open(f'{out}/{nm}.json', 'w').write(s); print(nm, len(s)//1024, 'KB')
