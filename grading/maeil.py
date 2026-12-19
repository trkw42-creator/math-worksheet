#!/usr/bin/env python3
"""매일수학 학습지 채점 도구.

사용법
  python3 maeil.py prepare 스캔.pdf 작업폴더
      → 쪽마다 모서리 표시로 반듯하게 맞추고 QR을 읽어 정답을 계산한 뒤,
        학생이 쓴 답 칸만 잘라 붙인 이미지(read_*.png)와 job.json을 만든다.
  python3 maeil.py finish 작업폴더/job.json 작업폴더/reads.json 결과.pdf
      → Claude가 읽은 답(reads.json)과 정답을 비교해 원본 스캔 위에
        동그라미·흰색 덮기·점수·별을 그려 PDF로 저장한다.

reads.json 형식 (쪽 번호는 1부터, 문항 번호는 2~12)
  {"1": {"2": "910", "3": "", ...},          ← 덧셈·뺄셈·곱셈: 답 숫자, 빈칸은 ""
   "2": {"2": "84,5", "3": "103,0", ...}}    ← 나머지가 나오는 나눗셈: "몫,나머지"
  python3 maeil.py zoom 작업폴더/job.json 쪽 문항   ← 애매한 칸 하나만 크게 보기
  다시 풀어 온 장: {"3": {"regrade": true, "prev": 7, "5": "640", "9": "77"}}
     → 적힌 문항만 다시 채점하고, 새 점수를 원래 점수 바로 밑에 쓴다.
"""
import json, math, os, sys, random

HERE = os.path.dirname(os.path.abspath(__file__))
GEOM = json.load(open(os.path.join(HERE, 'geometry.json'), encoding='utf-8'))
FONT = os.path.join(HERE, 'Kalam-Regular.ttf')

# ---------------------------------------------------------------- 문제 생성 (사이트와 똑같이)
def ca(a, b):
    c = k = 0
    while a or b:
        x = a % 10 + b % 10 + c; c = 1 if x >= 10 else 0; k += c; a //= 10; b //= 10
    return k

def sb(a, b):
    r = k = 0
    while a or b:
        d = a % 10 - b % 10 - r; r = 1 if d < 0 else 0; k += r; a //= 10; b //= 10
    return k

def mc(a, b):
    return any(int(d) * b >= 10 for d in str(a))

T = {
 'add3': dict(kind='add', A=(100, 999), B=(100, 999), v=[lambda a,b: ca(a,b)==1, lambda a,b: ca(a,b)==2, lambda a,b: ca(a,b)==3, lambda a,b: ca(a,b)>=1, lambda a,b: ca(a,b)==0]),
 'sub3': dict(kind='sub', A=(100, 999), B=(100, 999), pre=lambda a,b: a>b, v=[lambda a,b: sb(a,b)==1, lambda a,b: sb(a,b)==2, lambda a,b: sb(a,b)>=1, lambda a,b: sb(a,b)==0]),
 'mul21': dict(kind='mul', A=(11, 99), B=(2, 9), v=[mc, lambda a,b: not mc(a,b), lambda a,b: True]),
 'mul31': dict(kind='mul', A=(100, 999), B=(2, 9), v=[mc, lambda a,b: not mc(a,b), lambda a,b: True]),
 'mul22': dict(kind='mul', A=(11, 99), B=(11, 99), v=[lambda a,b: a%10 and b%10, lambda a,b: a%10 and b%10==0, lambda a,b: True]),
 'div1': dict(kind='div', A=(2, 89), B=(2, 9), v=[lambda a,b: a%b==0 and 2<=a//b<=9, lambda a,b: a%b>0 and a>b and a//b<=9]),
 'div21': dict(kind='div', A=(10, 99), B=(2, 9), pre=lambda a,b: a//b>=10, v=[lambda a,b: a%b==0, lambda a,b: a%b>0, lambda a,b: True]),
 'div31': dict(kind='div', A=(100, 999), B=(2, 9), v=[lambda a,b: a%b==0, lambda a,b: a%b>0, lambda a,b: True]),
}
PER = 12
M32 = 0xFFFFFFFF

def imul(a, b):
    return (a * b) & M32

def rng(seed):
    st = [seed & M32]
    def f():
        st[0] = (st[0] + 0x6D2B79F5) & M32
        s = st[0]
        t = imul(s ^ (s >> 15), 1 | s)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & M32) ^ t
        return ((t ^ (t >> 14)) & M32) / 4294967296
    return f

_pool = {}
def pool(tid, vi, seed):
    key = (tid, vi, seed)
    if key in _pool:
        return _pool[key]
    t = T[tid]; f = t['v'][vi]; pre = t.get('pre'); out = []
    for a in range(t['A'][0], t['A'][1] + 1):
        for b in range(t['B'][0], t['B'][1] + 1):
            if pre and not pre(a, b):
                continue
            if f(a, b):
                out.append(a * 1000 + b)
    r = rng(seed)
    for i in range(len(out) - 1, 0, -1):
        j = math.floor(r() * (i + 1)); out[i], out[j] = out[j], out[i]
    _pool[key] = out
    return out

def problems(tid, vi, seed, n):
    P = pool(tid, vi, seed); mx = len(P) // PER; k = (n - 1) % mx
    return [(x // 1000, x % 1000) for x in P[k * PER:k * PER + PER]]

def has_rem(tid, vi):
    """나머지가 나올 수 있는 나눗셈 난이도인가 (나머지 없음 난이도면 몫만 채점)."""
    return T[tid]['kind'] == 'div' and not (vi == 0)

def answer(tid, a, b):
    kind = T[tid]['kind']
    if kind == 'add': return str(a + b)
    if kind == 'sub': return str(a - b)
    if kind == 'mul': return str(a * b)
    return f"{a // b},{a % b}"

# ---------------------------------------------------------------- 이미지 처리
PXMM = 6.0                       # 반듯하게 맞춘 쪽: 1mm = 6px (210mm → 1260px)
MARKS = [(9.5, 9.5), (200.5, 9.5), (9.5, 287.5), (200.5, 287.5)]   # 모서리 표시 중심(mm)

def _cv():
    import cv2, numpy as np
    return cv2, np

def render_pdf(pdf, dpi=200):
    import fitz
    doc = fitz.open(pdf); out = []
    for pg in doc:
        pix = pg.get_pixmap(dpi=dpi)
        cv2, np = _cv()
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)
        img = cv2.cvtColor(img, cv2.COLOR_RGBA2BGR if pix.n == 4 else cv2.COLOR_RGB2BGR)
        out.append(img)
    return out

def find_marks(img):
    """네 모서리의 검은 사각형 중심을 찾는다 (원본 픽셀 좌표)."""
    cv2, np = _cv()
    h, w = img.shape[:2]; mm = w / 210.0
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    exp = (5 * mm) ** 2; cands = []
    for c in cnts:
        x, y, cw, ch = cv2.boundingRect(c); area = cv2.contourArea(c)
        if not (0.35 * exp < area < 2.8 * exp): continue
        if not (0.7 < cw / max(ch, 1) < 1.4): continue
        if area / (cw * ch) < 0.8: continue
        m = cv2.moments(c); cands.append((m['m10'] / m['m00'], m['m01'] / m['m00']))
    corners = [(0, 0), (w, 0), (0, h), (w, h)]; found = []
    for cx, cy in corners:
        best = min(cands, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2, default=None)
        if best is None or math.hypot(best[0] - cx, best[1] - cy) > 0.25 * math.hypot(w, h):
            return None
        found.append(best)
    return found

def homography(img):
    cv2, np = _cv()
    pts = find_marks(img)
    if pts is None:
        h, w = img.shape[:2]; s = w / 210.0
        pts = [(x * s, y * s) for x, y in MARKS]     # 표시를 못 찾으면 쪽 전체를 A4로 본다
        ok = False
    else:
        ok = True
    src = np.float32(pts); dst = np.float32([(x * PXMM, y * PXMM) for x, y in MARKS])
    H = cv2.getPerspectiveTransform(src, dst)
    return H, ok

def warp(img, H):
    cv2, np = _cv()
    return cv2.warpPerspective(img, H, (int(210 * PXMM), int(297 * PXMM)), borderValue=(255, 255, 255))

def read_qr(canon, img=None):
    cv2, np = _cv()
    det = cv2.QRCodeDetector()
    x0, y0 = int(165 * PXMM), 0
    crop = canon[y0:int(28 * PXMM), x0:int(203 * PXMM)]
    for src in (cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC), crop, canon, img):
        if src is None: continue
        try:
            txt, _, _ = det.detectAndDecode(src)
        except Exception:
            txt = ''
        if txt and txt.startswith('MS1|'):
            return txt
    return None

def parse_qr(txt):
    _, tid, vi, lay, ex, n, seed = txt.split('|')
    return dict(tid=tid, vi=int(vi), lay=lay, ex=int(ex), n=int(n), seed=int(seed, 16))

def geo_for(q):
    return GEOM[f"{q['tid']}|{q['vi']}|{q['lay']}|{q['ex']}"]

def abs_rect(cell, r):
    return (cell[0] + r[0], cell[1] + r[1], r[2], r[3])

def crop_mm(canon, r, pad=1.2):
    x, y, w, h = r
    x0 = max(0, int((x - pad) * PXMM)); y0 = max(0, int((y - pad) * PXMM))
    x1 = int((x + w + pad) * PXMM); y1 = int((y + h + pad) * PXMM)
    return canon[y0:y1, x0:x1]

CIRC = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫'

def _label_font(size):
    from PIL import ImageFont
    for f in ['/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
              'C:/Windows/Fonts/malgun.ttf', FONT]:
        if os.path.exists(f):
            try: return ImageFont.truetype(f, size)
            except Exception: pass
    return ImageFont.load_default()

def last_ink_row(canon, cell, rows, inset=0.9, thr=0.012):
    """계산 칸에서 연필 자국이 있는 가장 아래 줄 번호 (없으면 None)."""
    cv2, np = _cv()
    g = cv2.cvtColor(canon, cv2.COLOR_BGR2GRAY); last = None
    for k, r in enumerate(rows):
        x, y, w, h = abs_rect(cell, r)
        sub = g[int((y + inset) * PXMM):int((y + h - inset) * PXMM), int((x + inset) * PXMM):int((x + w - inset) * PXMM)]
        if sub.size and (sub < 150).mean() > thr:
            last = k
    return last

def prepare(pdf, outdir):
    cv2, np = _cv()
    from PIL import Image, ImageDraw
    os.makedirs(outdir, exist_ok=True)
    pages = render_pdf(pdf)
    job = dict(pdf=os.path.abspath(pdf), pages=[]); strips = []
    for pi, img in enumerate(pages, 1):
        H, ok = homography(img); canon = warp(img, H)
        txt = read_qr(canon, img)
        rec = dict(page=pi, marks=ok, H=H.tolist(), shape=list(img.shape[:2]))
        if not txt:
            rec['error'] = 'QR을 읽지 못함'; job['pages'].append(rec); continue
        q = parse_qr(txt); g = geo_for(q); probs = problems(q['tid'], q['vi'], q['seed'], q['n'])
        rec.update(q=q, expected={str(i + 1): answer(q['tid'], a, b) for i, (a, b) in enumerate(probs)},
                   problems={str(i + 1): [a, b] for i, (a, b) in enumerate(probs)})
        start = 1 if q['ex'] else 0
        tiles = []; rem = has_rem(q['tid'], q['vi']); rec['last_rows'] = {}
        for i in range(start, 12):
            cell = g['cells'][i]
            parts = [crop_mm(canon, abs_rect(cell, an['r'])) for an in g['ans']]
            if rem and g.get('rows'):
                k = last_ink_row(canon, cell, g['rows'])
                rec['last_rows'][str(i + 1)] = k
                if k is None:
                    parts.append(np.full_like(parts[0], 255))
                else:
                    ks = [j for j in (k - 1, k) if j >= 0]
                    parts.append(np.vstack([crop_mm(canon, abs_rect(cell, g['rows'][j]), pad=0.6) for j in ks]))
            hh = max(p.shape[0] for p in parts)
            parts = [cv2.copyMakeBorder(p, 0, hh - p.shape[0], 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255)) for p in parts]
            sep = np.full((hh, 10, 3), 255, np.uint8); sep[:, 4:6] = (200, 120, 0)
            row = parts[0]
            for p_ in parts[1:]: row = np.hstack([row, sep, p_])
            tiles.append((CIRC[i], row))
        strips.append((pi, tiles))
        job['pages'].append(rec)
    # 답 칸 모아 붙이기: 쪽마다 6칸씩 두 줄, 한 장에 4쪽씩
    TH, TW, COLS = 62, 230, 6; files = []
    font = _label_font(22); big = _label_font(26)
    for bi in range(0, len(strips), 4):
        blocks = []
        for pi, tiles in strips[bi:bi + 4]:
            nrow = (len(tiles) + COLS - 1) // COLS
            blk = Image.new('RGB', (70 + COLS * (TW + 34), nrow * (TH + 12) + 8), 'white'); d = ImageDraw.Draw(blk)
            d.text((6, 8), f'p{pi}', fill=(0, 0, 0), font=big)
            for k, (lab, t) in enumerate(tiles):
                s_ = min(TH / t.shape[0], TW / t.shape[1])
                t2 = cv2.resize(t, (max(1, int(t.shape[1] * s_)), max(1, int(t.shape[0] * s_))), interpolation=cv2.INTER_AREA)
                x = 70 + (k % COLS) * (TW + 34); y = 4 + (k // COLS) * (TH + 12)
                d.text((x, y + TH // 2 - 13), lab, fill=(30, 60, 200), font=font)
                blk.paste(Image.fromarray(cv2.cvtColor(t2, cv2.COLOR_BGR2RGB)), (x + 28, y))
            d.line([(0, blk.height - 2), (blk.width, blk.height - 2)], fill=(150, 150, 150), width=2)
            blocks.append(blk)
        W = max(b_.width for b_ in blocks); Hh = sum(b_.height for b_ in blocks)
        sheet = Image.new('RGB', (W, Hh), 'white'); y = 0
        for b_ in blocks: sheet.paste(b_, (0, y)); y += b_.height
        fn = os.path.join(outdir, f'read_{bi // 4 + 1}.png'); sheet.save(fn); files.append(fn)
    job['read_images'] = files
    json.dump(job, open(os.path.join(outdir, 'job.json'), 'w'), ensure_ascii=False)
    bad = [p['page'] for p in job['pages'] if 'error' in p]
    nomark = [p['page'] for p in job['pages'] if not p['marks']]
    print(f"쪽 {len(pages)}개 처리. 읽을 이미지: {', '.join(os.path.basename(f) for f in files)}")
    if bad: print('QR을 읽지 못한 쪽:', bad)
    if nomark: print('모서리 표시를 못 찾은 쪽(쪽 전체 기준으로 처리):', nomark)
    kinds = {p['q']['tid'] for p in job['pages'] if 'q' in p}
    if any(k.startswith('div') for k in kinds):
        print('나눗셈: 주황 세로줄 왼쪽은 몫 줄, 오른쪽은 계산 칸의 마지막 두 줄이다. 오른쪽의 아래 줄 숫자가 나머지 → "몫,나머지". 오른쪽이 비면 나머지는 "". 나머지 없음 난이도는 몫만.')

# ---------------------------------------------------------------- 그리기
RED = (200, 28, 32)

def norm(s):
    return str(s).replace(' ', '').replace('…', ',').replace('.', ',')

def is_right(tid, exp, got, has_rem):
    got = norm(got)
    if not got: return False
    if T[tid]['kind'] != 'div':
        return got.lstrip('0') == exp.lstrip('0') or got == exp
    q, r = exp.split(',')
    if not has_rem:
        return got.split(',')[0] == q
    p = got.split(',')
    return len(p) == 2 and p[0] == q and (p[1] or '0') == r

def to_orig(Hinv, xmm, ymm):
    cv2, np = _cv()
    p = np.float32([[[xmm * PXMM, ymm * PXMM]]]); o = cv2.perspectiveTransform(p, Hinv)[0][0]
    return float(o[0]), float(o[1])

def brush_layer(size):
    from PIL import Image
    return Image.new('L', size, 0)

def draw_circle(mask, cx, cy, diam, seed):
    """빨간 색연필로 쓱 그린 듯한 손그림 원 (반듯하되 기계적이지 않게)."""
    from PIL import ImageDraw
    rnd = random.Random(seed); d = ImageDraw.Draw(mask)
    R = diam / 2; width = max(3, diam * 0.075)
    start = rnd.uniform(0, 2 * math.pi); sweep = 2 * math.pi + rnd.uniform(0.35, 0.6)
    ax = 1 + rnd.uniform(-0.04, 0.04); ay = 1 + rnd.uniform(-0.04, 0.04); wob = rnd.uniform(0, 6.28)
    N = 140
    for k in range(N):
        t0 = k / N; t1 = (k + 1) / N
        def pt(t):
            a = start + sweep * t
            rr = R * (1 + 0.025 * math.sin(3 * a + wob) + (0.09 * (t - 0.85) / 0.15 if t > 0.85 else 0))
            return cx + rr * ax * math.cos(a), cy + rr * ay * math.sin(a)
        taper = min(1, t0 / 0.06) * (1 - max(0, (t0 - 0.82) / 0.18) * 0.85)
        w = max(1, width * (0.55 + 0.45 * taper))
        for s in range(3):   # 색연필 결
            jx, jy = rnd.uniform(-w * .18, w * .18), rnd.uniform(-w * .18, w * .18)
            (x0, y0), (x1, y1) = pt(t0), pt(t1)
            d.line([(x0 + jx, y0 + jy), (x1 + jx, y1 + jy)], fill=rnd.randint(150, 235), width=int(max(1, w * rnd.uniform(.55, .9))))

def draw_text(mask, text, x_right, cy, height, angle=6, seed=0):
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(FONT, int(height * 1.25))
    tmp = Image.new('L', (int(height * 1.2 * (len(text) + 1)), int(height * 2)), 0); d = ImageDraw.Draw(tmp)
    rnd = random.Random(seed)
    for k in range(4):
        d.text((height * .2 + rnd.uniform(-1, 1), height * .2 + rnd.uniform(-1, 1)), text, fill=rnd.randint(170, 235), font=font,
               stroke_width=max(1, int(height * .035)), stroke_fill=rnd.randint(150, 220))
    bb = tmp.getbbox(); tmp = tmp.crop(bb).rotate(angle, expand=True, resample=Image.BICUBIC)
    mask.paste(Image.eval(tmp, lambda v: v), (int(x_right - tmp.width), int(cy - tmp.height / 2)), tmp)
    return int(x_right - tmp.width), tmp.height

def draw_star(mask, cx, cy, size, seed):
    from PIL import ImageDraw
    rnd = random.Random(seed); d = ImageDraw.Draw(mask); pts = []
    for k in range(6):
        a = -math.pi / 2 + k * 4 * math.pi / 5
        pts.append((cx + size / 2 * math.cos(a) + rnd.uniform(-2, 2), cy + size / 2 * math.sin(a) + rnd.uniform(-2, 2)))
    for s in range(3):
        j = [(x + rnd.uniform(-1.5, 1.5), y + rnd.uniform(-1.5, 1.5)) for x, y in pts]
        d.line(j, fill=rnd.randint(170, 235), width=max(2, int(size * .07)), joint='curve')

def whiteout(img, Hinv, rect, inset=0.55):
    cv2, np = _cv()
    x, y, w, h = rect
    pts = [to_orig(Hinv, x + inset, y + inset), to_orig(Hinv, x + w - inset, y + inset),
           to_orig(Hinv, x + w - inset, y + h - inset), to_orig(Hinv, x + inset, y + h - inset)]
    cv2.fillConvexPoly(img, np.int32([[round(a), round(b)] for a, b in pts]), (255, 255, 255))

def finish(jobf, readsf, outpdf):
    cv2, np = _cv()
    from PIL import Image
    import fitz
    job = json.load(open(jobf, encoding='utf-8')); reads = json.load(open(readsf, encoding='utf-8'))
    pages = render_pdf(job['pdf']); src = fitz.open(job['pdf']); out = fitz.open(); summary = []
    for rec, img in zip(job['pages'], pages):
        pi = rec['page']; pg = src[pi - 1]
        if 'q' not in rec:
            out.insert_pdf(src, from_page=pi - 1, to_page=pi - 1); summary.append((pi, None, rec.get('error'))); continue
        q = rec['q']; g = geo_for(q); tid = q['tid']; hr = has_rem(tid, q['vi'])
        H = np.array(rec['H']); Hinv = np.linalg.inv(H)
        r = reads.get(str(pi), {}); regrade = bool(r.get('regrade'))
        h, w = img.shape[:2]; px = w / 1248.0       # 표시 크기 기준: 쪽 폭 1248px
        mask = Image.new('L', (w, h), 0)
        start = 1 if q['ex'] else 0; total = 12 - start; right = 0; wrongs = []
        items = range(start + 1, 13)
        for no in items:
            key = str(no)
            if regrade and key not in r: continue
            ok = is_right(tid, rec['expected'][key], r.get(key, ''), hr)
            cell = g['cells'][no - 1]
            if ok:
                right += 1; nx, ny = cell[0] + g['num'][0] + g['num'][2] / 2, cell[1] + g['num'][1] + g['num'][3] / 2
                cx, cy = to_orig(Hinv, nx, ny); draw_circle(mask, cx, cy, 120 * px, seed=pi * 100 + no)
            else:
                wrongs.append(no)
                for wr in g['w']:
                    whiteout(img, Hinv, abs_rect(cell, wr))
        score = (int(r.get('prev', 0)) + right) if regrade else right
        inst = g['inst']; sx, sy = to_orig(Hinv, inst[0] + inst[2], inst[1] + inst[3] / 2)
        if regrade: sy += 80 * px
        xl, th = draw_text(mask, f'{score}/{total}', sx - (60 * px if score == total else 0), sy, 74 * px, seed=pi)
        if score == total:
            draw_star(mask, sx - 25 * px, sy, 66 * px, seed=pi)
        # 빨간 표시를 곱하기로 얹기 (글씨 아래에 깔리게)
        m = np.asarray(mask, np.float32)[..., None] / 255.0
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32)
        col = np.array(RED, np.float32)
        res = rgb * (1 - m) + (rgb * col / 255.0) * m
        res = np.clip(res, 0, 255).astype(np.uint8)
        ok_, buf = cv2.imencode('.jpg', cv2.cvtColor(res, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
        np_ = out.new_page(width=pg.rect.width, height=pg.rect.height)
        np_.insert_image(np_.rect, stream=buf.tobytes())
        summary.append((pi, f'{score}/{total}', wrongs))
    out.save(outpdf, deflate=True)
    for pi, sc, extra in summary:
        if sc is None: print(f'p{pi}: 채점 못 함 ({extra})')
        else: print(f'p{pi}: {sc}' + (f'  틀린 문항 {extra}' if extra else ''))

def zoom(jobf, page, item):
    cv2, np = _cv()
    job = json.load(open(jobf, encoding='utf-8')); rec = job['pages'][page - 1]
    img = render_pdf(job['pdf'])[page - 1]; canon = warp(img, np.array(rec['H']))
    g = geo_for(rec['q']); c = g['cells'][item - 1]
    crop = canon[int(c[1] * PXMM):int((c[1] + c[3]) * PXMM), int(c[0] * PXMM):int((c[0] + c[2]) * PXMM)]
    crop = cv2.resize(crop, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)
    fn = os.path.join(os.path.dirname(jobf), f'zoom_p{page}_{item}.png'); cv2.imwrite(fn, crop); print(fn)

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'prepare': prepare(sys.argv[2], sys.argv[3])
    elif cmd == 'finish': finish(sys.argv[2], sys.argv[3], sys.argv[4])
    elif cmd == 'zoom':         # zoom job.json 쪽 문항 → 그 문항 칸 전체를 크게 잘라 zoom_p쪽_문항.png
        zoom(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
    elif cmd == 'answers':      # 정답만 보기: answers MS1|... 문자열
        q = parse_qr(sys.argv[2]); print([answer(q['tid'], a, b) for a, b in problems(q['tid'], q['vi'], q['seed'], q['n'])])
    else: print(__doc__)
