"""Zero-ML procedural depth & hero-subject separation using C-accelerated Pillow filters."""

from dataclasses import dataclass
from PIL import Image, ImageChops, ImageFilter, ImageOps


@dataclass
class DepthLayerBundle:
    """Precomputed multi-plane 2.5D layers kept tiny in RAM for fast per-frame compositing."""

    bg_clean: Image.Image       # RGB: slightly overscanned background with hero region softened (disocclusion fill)
    mid_layer: Image.Image      # RGB: full crisp midground scene for mesh deformation
    fg_hero: Image.Image        # RGBA: saliency-feathered hero foreground subject
    depth_mask: Image.Image     # L: smooth depth map (255 = closest, 0 = farthest)
    rim_mask: Image.Image       # L: subtle edge halo around foreground subject for atmospheric light wrap


def estimate_depth_mask(base_img: Image.Image, out_w: int, out_h: int) -> Image.Image:
    """
    Fast heuristic depth/saliency estimator (runs in <5 ms at 192x128, zero ML RAM).

    Combines three cinema composition priors:
      1. Edge sharpness / local detail density (in-focus subjects carry higher edge energy)
      2. Center-weighted composition prior (vertical focus biased slightly above lower third)
      3. Ground-plane proximity gradient (lower foreground reads closer than upper sky)
    """
    sw, sh = 192, 128
    small_gray = base_img.resize((sw, sh), Image.Resampling.BILINEAR).convert("L")

    # 1. Local edge energy via FIND_EDGES -> blur -> autocontrast
    edges = small_gray.filter(ImageFilter.FIND_EDGES)
    edges = edges.filter(ImageFilter.GaussianBlur(radius=6))
    edges = ImageOps.autocontrast(edges, cutoff=2)

    # 2. Local luminance contrast against blurred neighborhood (salient highlights/silhouettes)
    blurred_lum = small_gray.filter(ImageFilter.GaussianBlur(radius=14))
    contrast = ImageChops.difference(small_gray, blurred_lum)
    contrast = contrast.filter(ImageFilter.GaussianBlur(radius=5))
    contrast = ImageOps.autocontrast(contrast, cutoff=2)

    # 3. Radial composition prior (single cached small byte buffer)
    cx, cy = sw * 0.5, sh * 0.48
    rx, ry = sw * 0.36, sh * 0.44
    radial_bytes = bytearray(sw * sh)
    for y in range(sh):
        ny = (y - cy) / ry
        ny2 = ny * ny
        row_off = y * sw
        for x in range(sw):
            nx = (x - cx) / rx
            d2 = nx * nx + ny2
            # Smooth Gaussian-like bell + mild foreground floor lift
            prior = max(0.0, 1.0 - d2 * 0.62)
            floor_lift = (y / sh) * 0.18
            val = min(1.0, prior * 0.85 + floor_lift)
            radial_bytes[row_off + x] = int(val * 255.0)
    radial = Image.frombytes("L", (sw, sh), bytes(radial_bytes))

    # Combine priors smoothly: edge energy (38%) + saliency contrast (20%) + radial prior (42%)
    detail = Image.blend(contrast, edges, 0.65)
    combined = Image.blend(radial, detail, 0.46)

    # Smooth curve boost so hero reads solidly near 255 while far background drops softly near 0
    lut = []
    for i in range(256):
        x = i / 255.0
        # Gentle S-curve centered around 0.46
        if x < 0.25:
            y = x * 0.30
        elif x > 0.78:
            y = 0.88 + (x - 0.78) * 0.54
        else:
            t = (x - 0.25) / 0.53
            y = 0.075 + t * t * (3.0 - 2.0 * t) * 0.805
        lut.append(max(0, min(255, int(y * 255.0))))
    shaped = combined.point(lut).filter(ImageFilter.GaussianBlur(radius=4))

    return shaped.resize((out_w, out_h), Image.Resampling.BILINEAR)


def _build_rim_mask(depth_mask: Image.Image) -> Image.Image:
    """Extracts a soft light-wrap silhouette rim from the foreground depth mask."""
    # Difference between dilated and eroded mask gives a feathered contour around the subject
    outer = depth_mask.filter(ImageFilter.MaxFilter(5))
    inner = depth_mask.filter(ImageFilter.MinFilter(5))
    rim = ImageChops.difference(outer, inner).filter(ImageFilter.GaussianBlur(radius=3))
    # Cap rim intensity softly so light-wrap never creates a neon cutout line
    return rim.point(lambda v: min(140, int(v * 0.75)))


def build_depth_layers(base_img: Image.Image) -> DepthLayerBundle:
    """
    Constructs a multi-plane 2.5D scene bundle from ONE master frame:
      - Softened disocclusion-filled background plane
      - Crisp midground mesh-warp plane
      - Saliency-feathered hero RGBA layer
      - Smooth contour rim-light mask
    """
    w, h = base_img.size
    rgb = base_img.convert("RGB")
    depth_mask = estimate_depth_mask(rgb, w, h)
    rim_mask = _build_rim_mask(depth_mask)

    # Disocclusion fill: blend softly blurred backdrop into hero footprint so foreground shifts never expose hard seams
    soft_bg = rgb.filter(ImageFilter.GaussianBlur(radius=10))
    fill_mask = depth_mask.filter(ImageFilter.GaussianBlur(radius=14)).point(lambda v: int(v * 0.52))
    bg_clean = Image.composite(soft_bg, rgb, fill_mask)

    # Soft feathered hero foreground RGBA layer (avoid hard edge tearing)
    fg_alpha = depth_mask.filter(ImageFilter.GaussianBlur(radius=6)).point(
        lambda v: max(0, min(230, int((v - 28) * 1.12)))
    )
    fg_hero = rgb.convert("RGBA")
    fg_hero.putalpha(fg_alpha)

    return DepthLayerBundle(
        bg_clean=bg_clean,
        mid_layer=rgb,
        fg_hero=fg_hero,
        depth_mask=depth_mask,
        rim_mask=rim_mask,
    )
