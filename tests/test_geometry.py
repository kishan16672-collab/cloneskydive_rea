import unittest

from deskagent.geometry import (
    CaptureRegion,
    NormalizedBox,
    NormalizedPoint,
    normalized_box_to_pixels,
    normalized_to_pixels,
    pixels_to_normalized,
    scaled_size,
    virtual_desktop_absolute,
)


class GeometryTests(unittest.TestCase):
    def test_corners_and_negative_origin(self) -> None:
        region = CaptureRegion(-1920, 0, 3840, 1080)
        self.assertEqual(normalized_to_pixels(NormalizedPoint(0, 0), region), (-1920, 0))
        self.assertEqual(normalized_to_pixels(NormalizedPoint(1000, 1000), region), (1919, 1079))
        self.assertEqual(normalized_to_pixels(NormalizedPoint(500, 500), region), (0, 540))

    def test_roundtrip(self) -> None:
        region = CaptureRegion(100, 50, 800, 600)
        px, py = normalized_to_pixels(NormalizedPoint(250, 750), region)
        norm = pixels_to_normalized(px, py, region)
        self.assertAlmostEqual(norm.x, 250, delta=2)
        self.assertAlmostEqual(norm.y, 750, delta=2)

    def test_box_and_scaling(self) -> None:
        region = CaptureRegion(0, 0, 1000, 500)
        self.assertEqual(
            normalized_box_to_pixels(NormalizedBox(100, 200, 200, 100), region),
            (100, 100, 300, 150),
        )
        self.assertEqual(scaled_size(3840, 2160, 1.0, 1280), (1280, 720))
        self.assertEqual(scaled_size(1920, 1080, 0.5, 1280), (960, 540))

    def test_virtual_desktop_absolute(self) -> None:
        self.assertEqual(virtual_desktop_absolute(-1920, 0, -1920, 0, 3840, 1080), (0, 0))
        self.assertEqual(virtual_desktop_absolute(1920, 1080, -1920, 0, 3840, 1080), (65535, 65535))


if __name__ == "__main__":
    unittest.main()
