"""Run via python -m unittest discover -s tools/ui01 -p test_city_art.py."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from city_art import CITY, OUT, clean, digest, normalized, process, read


class Cleanup(unittest.TestCase):
    def test_fringe_dust_and_wire(self):
        image = Image.new("RGBA", (30, 30))
        image.putpixel((1, 1), (255, 255, 255, 4))
        image.putpixel((10, 10), (40, 45, 46, 255))
        image.putpixel((11, 10), (255, 255, 255, 43))
        image.putpixel((9, 10), (11, 220, 10, 75))
        image.putpixel((12, 10), (215, 215, 215, 6))
        image.putpixel((16, 15), (201, 205, 203, 26))
        original = image.tobytes()
        fixed, _, dust, fringe = clean(image)
        self.assertEqual(original, image.tobytes())
        self.assertEqual((dust, fringe), (1, 2))
        self.assertEqual(fixed.getpixel((11, 10)), (40, 45, 46, 43))
        self.assertEqual(fixed.getpixel((12, 10)), image.getpixel((12, 10)))
        self.assertEqual(fixed.getpixel((16, 15)), image.getpixel((16, 15)))

    def test_invalid_sources(self):
        for mode, color in [("RGB", "red"), ("RGBA", "red"), ("RGBA", 0)]:
            with self.assertRaises(ValueError):
                clean(Image.new(mode, (20, 20), color))

    def test_portrait_and_landscape(self):
        for size in [(21, 42), (42, 21)]:
            output = normalized(Image.new("RGBA", size, "blue"))
            self.assertEqual(output.size, (1536, 1536))
            box = output.getbbox()
            self.assertEqual(sorted([box[2] - box[0], box[3] - box[1]]), [630, 1260])


@unittest.skipUnless((OUT / "contact.png").exists(), "requires private exports")
class PrivateExports(unittest.TestCase):
    def test_all_artifacts(self):
        sprites = read(CITY / "sprites.json")
        self.assertEqual(len(sprites), 24)
        for key, s in sprites.items():
            with self.subTest(key=key):
                self.assertEqual(digest(Path(s["source"])), s["sha256"])
                path = OUT / (key + ".png")
                self.assertEqual(digest(path), s["normalized"]["sha256"])
                with Image.open(path) as master:
                    self.assertEqual((master.mode, master.size), ("RGBA", (1536, 1536)))
                    left, t, r, b = master.getbbox()
                    self.assertGreaterEqual(min(left, t, 1536 - r, 1536 - b), 123)
                    self.assertAlmostEqual(
                        max(r - left, b - t) / 1536, 0.82, delta=0.005
                    )
                for f in s["files"]:
                    file = CITY / "sprites" / f["name"]
                    self.assertEqual(digest(file), f["sha256"])
                    self.assertEqual(file.stat().st_size, f["bytes"])
                    with Image.open(file) as img:
                        self.assertEqual(img.size, (f["width"], f["height"]))
                        self.assertEqual(img.mode, "RGBA")
                        left, t, r, b = img.getbbox()
                        self.assertGreaterEqual(
                            min(left, t, img.width - r, img.height - b), f["pad"]
                        )
                        self.assertGreater(
                            sum(img.getchannel("A").histogram()[1:255]), 0
                        )

    def test_repeat_one(self):
        cfg = read(Path(__file__).with_name("buildings.json"))
        with TemporaryDirectory(dir=OUT) as tmp:
            result = process(
                "airfield", cfg["airfield"], read(CITY / "anchors.json"), Path(tmp)
            )
            expected = read(CITY / "sprites.json")["airfield"]
            self.assertEqual(result["files"], expected["files"])
            self.assertEqual(result["normalized"], expected["normalized"])
