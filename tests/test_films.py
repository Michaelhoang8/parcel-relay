"""The light box page is built from what's in the repository, and its small pictures are the scanner's."""

import base64
import io
import json
import unittest

import numpy as np
from PIL import Image

from films.build import HERE, page
from films.pictures import shrink
from films.record import K, pictures


class Films(unittest.TestCase):
    def test_the_committed_page_is_current(self):
        self.assertEqual((HERE / "index.html").read_text(encoding="utf-8"), page())

    def test_each_small_picture_is_closest_to_its_own_original(self):
        small = [np.asarray(Image.open(io.BytesIO(base64.b64decode(one))).convert("L"), dtype=float) for one in json.loads((HERE / "page/films.json").read_text())]
        big = [np.asarray(shrink(one), dtype=float) for one in pictures()]
        for i, one in enumerate(small):
            self.assertEqual(int(np.argmin([np.abs(one - other).mean() for other in big])), i)

    def test_a_mirrored_picture_really_is_different(self):
        one = pictures()[K - 1].pixel_array
        self.assertGreater(np.abs(one.astype(int) - one[:, ::-1].astype(int)).max(), 100)


if __name__ == "__main__":
    unittest.main()
