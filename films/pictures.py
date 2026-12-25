"""Shrink the twelve scanner pictures for the page. Same brightness settings the scanner chose. python -m films.pictures"""

import base64
import io
import json

import numpy as np
from PIL import Image

from .record import HERE, pictures

BOX = (95, 137, 345, 387)  # left, top, right, bottom: the tubes, without the empty black around them


def shrink(one):
    low = float(one.WindowCenter) - float(one.WindowWidth) / 2
    grey = np.clip((one.pixel_array.astype(float) - low) / float(one.WindowWidth) * 255, 0, 255).astype("uint8")
    return Image.fromarray(grey).crop(BOX)


if __name__ == "__main__":
    out = []
    for one in pictures():
        file = io.BytesIO()
        shrink(one).save(file, "WEBP", quality=88, method=6)
        out.append(base64.b64encode(file.getvalue()).decode())
    (HERE / "page/films.json").write_text(json.dumps(out, indent=0) + "\n", encoding="utf-8", newline="\n")
    print(sum(map(len, out)) // 1024, "KB")
