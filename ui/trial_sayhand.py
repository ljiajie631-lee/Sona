"""Native SonaDesk/Sona dry-run trial worker for a single Qt-rendered sample.

Zero Freefall dependency and no OS input injection: validates geometry and
action parameters strictly, encodes the sample PNG to JPEG with Pillow, and
emits deterministic dry-run events matching ControlTrial's verification contract.
"""
import base64
import io
import json
import re
import sys

from PIL import Image


def prepare(action, code, x, y, png):
    if action not in ("fill", "verify") or not re.fullmatch(r"SONA-[0-9]{4}", code):
        raise ValueError("invalid trial")
    with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
        width, height = image.size
        if width > 1024 or height > 768 or not (0 <= x < width and 0 <= y < height):
            raise ValueError("invalid geometry")
        rgb = image.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=92)
        jpeg_bytes = buf.getvalue()
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode("ascii")
    if action == "fill":
        events = [["unicode", None, None, "left", code]]
    else:
        events = [
            [kind, x + 0.5, y + 0.5, "left", None]
            for kind in ("mouse_move", "mouse_down", "mouse_up")
        ]
    return {"engine": "sayhand-dry-run", "image": data_url, "events": events}


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(2)
    _, action, code, x, y = sys.argv
    print(json.dumps(prepare(action, code, int(x), int(y), sys.stdin.buffer.read())))
