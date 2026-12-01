"""Turn a local image into the 512x512 PNG the game uses for badges and portraits.

Pillow is optional: with it any common image is converted (and its metadata dropped);
without it the file must already be a 512x512 PNG.
"""
from __future__ import annotations

import hashlib
import io
import os
import struct

SIZE = 512
MAX_BYTES = 20 * 1024 * 1024
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


class ImageError(ValueError):
    pass


def _png_size(data: bytes):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def to_game_png(path: str) -> bytes:
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise ImageError(f"image not found: {path}")
    if os.path.splitext(path)[1].lower() not in EXTS:
        raise ImageError(f"unsupported image type; use one of {sorted(EXTS)}")
    if os.path.getsize(path) > MAX_BYTES:
        raise ImageError("image is larger than 20 MB")
    data = open(path, "rb").read()
    try:
        from PIL import Image
    except ImportError:
        if _png_size(data) != (SIZE, SIZE):
            raise ImageError("without Pillow installed the image must already be a 512x512 PNG")
        return data
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            im = im.convert("RGBA")
            im.thumbnail((SIZE, SIZE), Image.LANCZOS)
            canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
            canvas.paste(im, ((SIZE - im.width) // 2, (SIZE - im.height) // 2))
            out = io.BytesIO()
            canvas.save(out, "PNG", optimize=True)          # re-encoded: no EXIF or other metadata
            return out.getvalue()
    except (OSError, ValueError) as e:
        raise ImageError(f"could not read the image: {e}")


def file_name(png: bytes) -> str:
    return hashlib.md5(png).hexdigest() + ".png"
