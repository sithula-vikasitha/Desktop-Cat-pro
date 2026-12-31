"""
Extract transparent animation frames from the pixel-cat sprite sheet.

    python extract_sprites.py Pixel_Cat_Animation_Sprite_Sheet.png [--scale 0.6]

Needs: pillow, numpy, scipy   (only for this step - the pet itself needs just Python)
Writes frames/<anim>_<n>.png (facing right) and frames/<anim>_<n>_L.png (facing left)
plus frames/meta.json (per-frame anchor info, canvas size).
"""
import sys, json, os, argparse
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

ap = argparse.ArgumentParser()
ap.add_argument("sheet")
ap.add_argument("--scale", type=float, default=0.6)
ap.add_argument("--out", default="frames")
args = ap.parse_args()

img = Image.open(args.sheet).convert("RGB")
A = np.array(img).astype(int)

# name: (panel box, title-tag box, label-row y, x-splits between frames)
SHEET = {
 "idle":   ((15,15,718,267),  (15,15,292,62),   243, [33,130,226,320,410,506,597,702]),
 "walk":   ((732,15,1522,267),(732,15,884,60),  241, [748,873,1014,1136,1254,1346,1430,1520]),
 "run":    ((15,283,858,503), (15,283,150,324), 478, [18,142,266,372,497,610,718,852]),
 "sit":    ((873,280,1522,517),(873,280,995,323),498,[890,986,1084,1186,1292,1394,1505]),
 "sleep":  ((15,519,858,738), (15,519,167,564), 709, [22,131,233,338,441,546,648,749,852]),
 "jump":   ((873,531,1522,742),(873,531,1010,574),727,[878,987,1100,1228,1340,1505]),
 "play":   ((15,753,763,1004),(15,753,327,799), 968, [22,137,236,343,451,555,655,760]),
 "stretch":((778,755,1322,1004),(778,755,968,799),972,[786,880,968,1063,1195,1312]),
}

def panel_fg(sub, bg, thr=22):
    """foreground mask for a whole panel: everything not connected-to-the-border background / soft shadow"""
    d = np.sqrt(((sub - bg) ** 2).sum(2))
    ratio = sub / np.maximum(bg, 1)
    spread = ratio.max(2) - ratio.min(2)
    shadow = (ratio.max(2) <= 1.03) & (ratio.min(2) >= 0.42) & (spread < 0.15)   # uniformly darker panel colour
    # seal hairline gaps in the dark outline so the flood-fill can't leak into pale fur
    sealed = ndi.binary_closing((d > 60) & ~shadow, structure=np.ones((3, 3)), iterations=1) & ~shadow
    lab, _ = ndi.label(((d < thr) | shadow) & ~sealed)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    return ~np.isin(lab, list(edge)), d


def finish_cell(fg, sub, d):
    """tidy one frame's mask: drop specks / zzz, fill holes, peel light anti-aliased halo"""
    fg = ndi.binary_opening(fg, iterations=1)
    lab, n = ndi.label(ndi.binary_dilation(fg, iterations=3))
    if n == 0:
        return None
    areas = ndi.sum(fg, lab, range(1, n + 1))
    keep = [i + 1 for i, a in enumerate(areas) if a >= 0.12 * max(areas)]
    fg = fg & np.isin(lab, keep)
    fg = ndi.binary_fill_holes(fg)
    lum = sub.mean(2)
    for _ in range(2):
        border = fg & ndi.binary_dilation(~fg)
        fg = fg & ~(border & (d < 55) & (lum > 170))
    return fg


frames = {}
for name, (pb, tb, ly, xs) in SHEET.items():
    x0, y0, x1, y1 = pb
    bg = np.median(A[y0 + 60:y1 - 45, x0 + 6:x0 + 14].reshape(-1, 3), axis=0)
    W = A.copy()
    W[tb[1]:tb[3], tb[0]:tb[2]] = bg
    W[ly - 9:ly + 9, x0:x1] = bg
    sub = W[y0 + 6:y1 - 6, x0:x1]
    fg, d = panel_fg(sub, bg, thr={'sit': 12, 'play': 16}.get(name, 22))   # pale fur ~ pastel panel colour on sit/play
    fg[:, :4] = fg[:, -4:] = False
    bounds = [x - x0 for x in xs]                       # cell edges in panel coords
    ncell = len(bounds) - 1
    maxw = max(np.diff(bounds)) * 1.2
    lab, n = ndi.label(fg, structure=np.ones((3, 3)))
    cells = [np.zeros_like(fg) for _ in range(ncell)]
    cols = np.arange(fg.shape[1])[None, :].repeat(fg.shape[0], 0)
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None:
            continue
        comp = lab == i
        if comp.sum() < 12:
            continue
        w = sl[1].stop - sl[1].start
        cx = cols[comp].mean()
        if w <= maxw:                                   # one cat (or a bit of one): whole cluster goes to one cell
            k = int(np.clip(np.searchsorted(bounds, cx) - 1, 0, ncell - 1))
            cells[k] |= comp
        else:                                           # cats touching: fall back to vertical cuts
            for k in range(ncell):
                cells[k] |= comp & (cols >= bounds[k]) & (cols < bounds[k + 1])
    for k in range(ncell):
        m = finish_cell(cells[k], sub, d)
        if m is None:
            continue
        ys_, xs_ = np.where(m)
        t, b, l, r = ys_.min(), ys_.max() + 1, xs_.min(), xs_.max() + 1
        rgba = np.zeros(m.shape + (4,), np.uint8)
        rgba[..., :3] = sub.astype(np.uint8)
        rgba[..., 3] = m * 255
        spr = Image.fromarray(rgba).crop((l, t, r, b))
        a_ = np.array(spr)[..., 3] > 0
        lower = a_[a_.shape[0] // 2:]
        cx = np.where(lower)[1].mean()                  # anchor = centre of mass of legs/body (ignores tail & head)
        frames.setdefault(name, []).append((spr, cx))

# scale + common canvas
S = args.scale
scaled = {}
for k, lst in frames.items():
    scaled[k] = []
    for spr, cx in lst:
        w, h = max(1, round(spr.width * S)), max(1, round(spr.height * S))
        s = spr.resize((w, h), Image.LANCZOS)
        al = np.array(s)[..., 3]
        arr = np.array(s); arr[..., 3] = np.where(al >= 140, 255, 0)   # hard alpha: Tk colour-key friendly
        scaled[k].append((Image.fromarray(arr), cx * S))

halfw = int(max(max(cx, s.width - cx) for l in scaled.values() for s, cx in l)) + 2
CH = max(s.height for l in scaled.values() for s, cx in l) + 2
CW = halfw * 2
os.makedirs(args.out, exist_ok=True)
meta = {"canvas": [CW, CH], "anims": {}, "tops": {}}
for k, lst in scaled.items():
    meta["anims"][k] = len(lst)
    meta["tops"][k] = []
    for i, (s, cx) in enumerate(lst, 1):
        c = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
        c.paste(s, (int(round(halfw - cx)), CH - s.height), s)   # feet on the bottom edge
        meta["tops"][k].append(c.getbbox()[1])      # first opaque row (for placing hearts / zzz)
        c.save(f"{args.out}/{k}_{i}.png")
        c.transpose(Image.FLIP_LEFT_RIGHT).save(f"{args.out}/{k}_{i}_L.png")
json.dump(meta, open(f"{args.out}/meta.json", "w"), indent=1)
print("canvas", CW, "x", CH, {k: len(v) for k, v in scaled.items()})

# contact sheet for eyeballing
rows = len(scaled); mx = max(len(v) for v in scaled.values())
sheet = Image.new("RGBA", (mx * CW, rows * CH), (120, 160, 120, 255))
for r, (k, lst) in enumerate(scaled.items()):
    for i in range(len(lst)):
        f = Image.open(f"{args.out}/{k}_{i+1}.png")
        sheet.paste(f, (i * CW, r * CH), f)
sheet.save("contact_sheet.png")
