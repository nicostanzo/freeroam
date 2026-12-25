"""Screen capture helper built on top of `mss` and `Pillow`."""

import base64
import io
import threading

_THREAD_LOCAL = threading.local()


def capture(rect=None, max_side=1280, quality=75):
    """Capture the whole desktop or a window rectangle as a base64 JPEG."""
    import mss
    from PIL import Image

    sct = getattr(_THREAD_LOCAL, "mss", None)
    if sct is None:
        sct = mss.mss()
        _THREAD_LOCAL.mss = sct

    if rect is None:
        monitor = sct.monitors[0]
        box = {
            "left": monitor["left"],
            "top": monitor["top"],
            "width": monitor["width"],
            "height": monitor["height"],
        }
    else:
        left, top, right, bottom = rect
        box = {
            "left": left,
            "top": top,
            "width": max(1, right - left),
            "height": max(1, bottom - top),
        }

    raw_shot = sct.grab(box)
    image = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")

    scale = min(1.0, float(max_side) / max(image.width, image.height))
    if scale < 1.0:
        new_size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(new_size, Image.BILINEAR)

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)

    return {
        "mimeType": "image/jpeg",
        "data": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "rect": [box["left"], box["top"], box["left"] + box["width"], box["top"] + box["height"]],
        "scale": round(scale, 4),
    }
