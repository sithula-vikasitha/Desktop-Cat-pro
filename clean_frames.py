"""Clean sprite frames: remove floor-shadow strips, fill holes in the body."""
import json, sys
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
D = sys.argv[1]
meta = json.load(open(f"{D}/meta.json")); CW, CH = meta["canvas"]
S4 = np.ones((3, 3), bool)
tops = {}
for anim, n in meta["anims"].items():
    tops[anim] = []
    for i in range(1, n + 1):
        a = np.array(Image.open(f"{D}/{anim}_{i}.png").convert("RGBA"))
        al = a[..., 3] > 0
        r, g, b = (a[..., k].astype(int) for k in range(3))
        ys, xs = np.where(al)
        bot = ys.max()
        # 1) floor shadow: sand (play) and blue (stretch) colours in the lowest rows
        rows = np.zeros_like(al); rows[max(0, bot - 14):] = True
        sand = (r >= 215) & (g >= 175) & (g <= 225) & (b >= 120) & (b <= 170) & ((r - b) >= 70) & ((g - b) >= 35)
        blue = (b - r >= 16) & (b - g >= 6)
        shadow = al & rows & (sand | blue)
        if not anim == "play":
            shadow &= blue & ~sand
        if True:
            # keep only shadow touching the bottom area of the sprite (not collar / yarn)
            lab, k = ndi.label(shadow, structure=S4)
            keep = np.zeros_like(shadow)
            for j in range(1, k + 1):
                m = lab == j
                if m.sum() >= 3 and np.where(m)[0].max() >= bot - 3:
                    keep |= m
            shadow = keep
        al2 = al & ~shadow
        al2 = ndi.binary_opening(al2, structure=S4) | (al2 & ~ndi.binary_opening(al2, structure=S4) & ndi.binary_dilation(ndi.binary_opening(al2, structure=S4)))
        # drop tiny floating specks
        lab, k = ndi.label(al2, structure=np.ones((3, 3)))
        if k > 1:
            sz = ndi.sum(al2, lab, range(1, k + 1))
            big = sz.max()
            al2 = np.isin(lab, [j + 1 for j, s in enumerate(sz) if s >= 0.04 * big or s >= 40])
        # 2) holes: fully enclosed + slits narrow enough to be fur gaps (closing only inside the silhouette)
        filled = ndi.binary_fill_holes(al2)
        closed = ndi.binary_closing(al2, structure=S4, iterations=4)
        closed = ndi.binary_fill_holes(closed)
        # closing is allowed only where the gap is surrounded on both sides horizontally or vertically (a real hole, not a leg gap)
        gap = closed & ~al2
        lab, k = ndi.label(gap, structure=S4)
        newpix = filled & ~al2
        for j in range(1, k + 1):
            m = lab == j
            yy, xx = np.where(m)
            cnt = 0
            for (y, x) in zip(yy, xx):
                row = al2[y]; col = al2[:, x]
                if row[max(0, x - 8):x].any() and row[x + 1:x + 9].any() and col[max(0, y - 8):y].any() and col[y + 1:y + 9].any():
                    cnt += 1
            if cnt >= 0.5 * m.sum() and m.sum() <= 500:
                newpix |= m
        # colour of new pixels: nearest *light* opaque pixel (white/cream fur) else nearest opaque
        out = a.copy()
        out[~al2] = 0
        if newpix.any():
            lum = (r * 3 + g * 6 + b) / 10.0
            src = al2 & (lum > 175)
            if src.sum() < 10:
                src = al2
            _, (iy, ix) = ndi.distance_transform_edt(~src, return_indices=True)
            for (y, x) in zip(*np.where(newpix)):
                out[y, x, :3] = a[iy[y, x], ix[y, x], :3]
                out[y, x, 3] = 255
        # 3) re-ground: after shadow removal lower the sprite so feet touch the bottom row
        alf = out[..., 3] > 0
        ys2 = np.where(alf)[0]
        shift = (CH - 1) - ys2.max() if shadow.any() else 0
        shift = int(max(0, min(shift, 8)))
        if shift:
            out = np.roll(out, shift, axis=0); out[:shift] = 0
        im = Image.fromarray(out)
        im.save(f"{D}/{anim}_{i}.png")
        im.transpose(Image.FLIP_LEFT_RIGHT).save(f"{D}/{anim}_{i}_L.png")
        tops[anim].append(int(im.getbbox()[1]))
meta["tops"] = tops
json.dump(meta, open(f"{D}/meta.json", "w"), indent=1)
print("cleaned")
