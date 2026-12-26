import unittest

from PIL import Image, ImageDraw

from deskagent.capture.base import Frame
from deskagent.capture.diff import FrameDiffer
from deskagent.geometry import CaptureRegion


def _frame(color: tuple[int, int, int], box: tuple[int, int, int, int] | None = None) -> Frame:
    img = Image.new("RGB", (320, 180), color)
    if box:
        ImageDraw.Draw(img).rectangle(box, fill=(255, 255, 255))
    return Frame(image=img, region=CaptureRegion(0, 0, 320, 180))


class DiffTests(unittest.TestCase):
    def test_unchanged_then_changed(self) -> None:
        differ = FrameDiffer(threshold=0.01, changed_ratio=0.01, min_interval_ms=0)
        self.assertTrue(differ.is_changed(_frame((20, 20, 20)))[0])
        self.assertFalse(differ.is_changed(_frame((20, 20, 20)))[0])
        self.assertTrue(differ.is_changed(_frame((20, 20, 20), (40, 40, 120, 100)))[0])

    def test_min_interval_and_force(self) -> None:
        differ = FrameDiffer(threshold=0.01, min_interval_ms=5000)
        self.assertTrue(differ.is_changed(_frame((0, 0, 0)), force=True)[0])
        self.assertFalse(differ.is_changed(_frame((255, 255, 255)))[0])
        self.assertTrue(differ.is_changed(_frame((255, 255, 255)), force=True)[0])


if __name__ == "__main__":
    unittest.main()
