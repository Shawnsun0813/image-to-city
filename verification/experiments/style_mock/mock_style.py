"""2D mock of a 'painterly style pack' applied to existing render captures.
Simulates: (1) colour taken from the painting, (2) line layer, (3) paper/bare areas, (4) flattened brush patches.
Usage: python mock_style.py <city_dir> <style: cezanne|ukiyoe>
Reads <city_dir>/painting.jpg and <city_dir>/orig/*.png, writes <city_dir>/mock/*.png
"""
import sys, glob, os
import numpy as np, cv2

city, style = sys.argv[1], sys.argv[2]
rng = np.random.default_rng(7)

paint = cv2.imread(os.path.join(city, "painting.jpg"))
h0, w0 = paint.shape[:2]
# ignore frame/margins of the painting (outer 4%)
m = int(0.04 * min(h0, w0))
pcore = paint[m:h0 - m, m:w0 - m]
p_lab = cv2.cvtColor(pcore, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
sample = p_lab[rng.choice(len(p_lab), min(60000, len(p_lab)), replace=False)]
K = 14
_, labels, centers = cv2.kmeans(sample, K, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.5), 4, cv2.KMEANS_PP_CENTERS)
p_mean, p_std = p_lab.mean(0), p_lab.std(0)
# paper colour = most common light, low-chroma cluster
counts = np.bincount(labels.ravel(), minlength=K)
chroma = np.hypot(centers[:, 1] - 128, centers[:, 2] - 128)
paper_idx = np.argmax(counts * (centers[:, 0] > 150) / (1 + chroma))
paper = centers[paper_idx]

def to_lab(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)

def to_bgr(lab):
    return cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)

def brush_noise(shape, scale, ang):
    """Oriented low-frequency noise = brush direction."""
    n = rng.random((shape[0] // scale + 2, shape[1] // scale + 2)).astype(np.float32)
    n = cv2.resize(n, (shape[1], shape[0]), interpolation=cv2.INTER_CUBIC)
    k = np.zeros((15, 15), np.float32); k[7, :] = 1
    M = cv2.getRotationMatrix2D((7, 7), ang, 1.0)
    k = cv2.warpAffine(k, M, (15, 15)); k /= k.sum()
    return cv2.filter2D(n, -1, k)

def process(path, out):
    img = cv2.imread(path)
    H, W = img.shape[:2]
    lab = to_lab(img)
    # 1) colour from painting: Reinhard statistics transfer + soft snap to painting palette
    r_mean, r_std = lab.reshape(-1, 3).mean(0), lab.reshape(-1, 3).std(0) + 1e-3
    lab_t = (lab - r_mean) / r_std * p_std + p_mean
    lab = 0.25 * lab + 0.75 * lab_t
    flat = lab.reshape(-1, 3)
    d = ((flat[:, None, :] - centers[None, :, :]) ** 2).sum(-1)
    near = centers[d.argmin(1)].reshape(lab.shape)
    lab = 0.6 * lab + 0.4 * near
    # 2) flatten into patches (painterly abstraction)
    bgr = to_bgr(lab)
    if style == "cezanne":
        bgr = cv2.bilateralFilter(bgr, 9, 40, 9)
        bgr = cv2.bilateralFilter(bgr, 9, 30, 9)
    else:  # ukiyoe: flat fills
        bgr = cv2.pyrMeanShiftFiltering(bgr, 8, 18)
    lab = to_lab(bgr)
    # 3) paper / bare canvas
    L = lab[:, :, 0]
    chroma_r = np.hypot(lab[:, :, 1] - 128, lab[:, :, 2] - 128)
    if style == "cezanne":
        bn = brush_noise((H, W), 60, 35)
        # only light, low-chroma ground thins out to bare canvas, stronger toward the bottom foreground
        yy = np.linspace(0, 1, H)[:, None]
        bare = np.clip((L - 140) / 50, 0, 1) * np.clip(1 - chroma_r / 30, 0, 1)
        bare = np.clip(bare * (0.35 + 0.6 * yy) + (bn - 0.5) * 0.4 * bare, 0, 0.7)
        lab = lab * (1 - bare[..., None]) + paper * bare[..., None]
        # visible directional brush patches
        lab[:, :, 0] += (brush_noise((H, W), 5, 35) - 0.5) * 10
    else:
        # paper grain + soft bokashi darkening towards top of sky and bottom of water
        grain = rng.normal(0, 2.2, (H, W)).astype(np.float32)
        lab[:, :, 0] += cv2.GaussianBlur(grain, (0, 0), 0.8)
    # 4) line layer from colour/luminance edges
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = cv2.GaussianBlur(g, (0, 0), 1.2)
    edges = cv2.Canny(g, 25, 70)
    if style == "cezanne":
        dash = (brush_noise((H, W), 6, 0) > 0.45).astype(np.uint8)
        e = (edges > 0).astype(np.float32) * dash
        e = cv2.GaussianBlur(e, (0, 0), 0.6) * 0.55
        line_col = np.array([95, 128, 120], np.float32)  # grey-blue pencil
    else:
        e = cv2.dilate((edges > 0).astype(np.uint8), np.ones((2, 2), np.uint8)).astype(np.float32)
        e = cv2.GaussianBlur(e, (0, 0), 0.5) * 0.85
        line_col = np.array([45, 128, 128], np.float32)  # sumi ink
    lab = lab * (1 - e[..., None]) + line_col * e[..., None]
    cv2.imwrite(out, to_bgr(lab))

os.makedirs(os.path.join(city, "mock"), exist_ok=True)
for p in sorted(glob.glob(os.path.join(city, "orig", "*.png"))):
    process(p, os.path.join(city, "mock", os.path.basename(p)))
    print("ok", os.path.basename(p))
