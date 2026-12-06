"""
Everything that touches actual photo files: listing, fast decoding for
previews/thumbnails, and pulling EXIF details.
"""
import os
from datetime import datetime

from PIL import Image, ImageOps

from . import config


def is_photo_name(f):
    # skip hidden files -- notably macOS "._IMG_001.JPG" AppleDouble files,
    # which Finder litters on exFAT/FAT SD cards and USB drives: they end in
    # .JPG but aren't images, and would crash the preview
    return not f.startswith(".") and f.lower().endswith((".jpg", ".jpeg", ".png"))


def list_files():
    return sorted(f for f in os.listdir(config.SRC) if is_photo_name(f))


def fast_open(path, target_size):
    """Open an image and, for JPEGs, tell the decoder to downsample while
    decoding instead of decoding full resolution and shrinking after --
    much faster for large photos when we only need a small preview."""
    img = Image.open(path)
    try:
        img.draft("RGB", target_size)
    except Exception:
        pass
    return ImageOps.exif_transpose(img)


def _format_exposure(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f <= 0:
        return None
    return f"1/{round(1 / f)}s" if f < 1 else f"{f:g}s"


def _format_fnumber(v):
    try:
        return f"f/{float(v):.1f}"
    except (TypeError, ValueError):
        return None


def _format_focal(v):
    try:
        return f"{float(v):.0f}mm"
    except (TypeError, ValueError):
        return None


def get_photo_info(path):
    info = {
        "width": None, "height": None, "size_bytes": None,
        "date": None, "camera": None, "iso": None,
        "exposure": None, "fnumber": None, "focal_length": None,
    }
    try:
        info["size_bytes"] = os.path.getsize(path)
    except OSError:
        pass
    try:
        img = Image.open(path)
        info["width"], info["height"] = img.size
        exif = img.getexif()
        make = exif.get(0x010F)
        model = exif.get(0x0110)
        if model:
            model = str(model).strip()
            info["camera"] = f"{str(make).strip()} {model}".strip() if make else model

        try:
            exif_ifd = exif.get_ifd(0x8769)
        except Exception:
            exif_ifd = {}

        date = exif_ifd.get(0x9003) or exif.get(0x0132)
        if date:
            info["date"] = str(date).replace(":", "-", 2)

        iso = exif_ifd.get(0x8827)
        if iso is not None:
            info["iso"] = iso[0] if isinstance(iso, (tuple, list)) else iso

        exposure = exif_ifd.get(0x829A)
        if exposure is not None:
            info["exposure"] = _format_exposure(exposure)

        fnumber = exif_ifd.get(0x829D)
        if fnumber is not None:
            info["fnumber"] = _format_fnumber(fnumber)

        focal = exif_ifd.get(0x920A)
        if focal is not None:
            info["focal_length"] = _format_focal(focal)
    except Exception:
        pass
    return info


def dhash(path, size=8):
    """64-bit difference hash: tiny grayscale thumbnail, one bit per
    'is this pixel brighter than its right neighbour'. Near-identical shots
    land a few bits apart even after re-encoding or slight exposure changes."""
    img = fast_open(path, (size * 8, size * 8)).convert("L").resize((size + 1, size), Image.BILINEAR)
    px = list(img.tobytes())  # "L" mode: one byte per pixel
    bits = 0
    for row in range(size):
        for col in range(size):
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


_capture_cache = {}


def capture_time(path):
    """EXIF capture time as a unix timestamp (None if missing). Cached per
    (path, mtime) -- bulk mode asks for a couple hundred of these at once."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    key = (path, mtime)
    if key in _capture_cache:
        return _capture_cache[key]
    ts = None
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            try:
                raw = exif.get_ifd(0x8769).get(0x9003)
            except Exception:
                raw = None
            raw = raw or exif.get(0x0132)
            if raw:
                ts = datetime.strptime(str(raw).strip()[:19], "%Y:%m:%d %H:%M:%S").timestamp()
    except Exception:
        pass
    _capture_cache[key] = ts
    return ts
