import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QColor, QImage

from cherry.desktop.capture import (
    MAXIMUM_EDGE,
    MAXIMUM_PIXELS,
    image_has_visual_detail,
    model_image_size,
)


def test_solid_gpu_surface_is_rejected_as_blank() -> None:
    image = QImage(64, 64, QImage.Format.Format_RGB32)
    image.fill(QColor(39, 39, 39))

    assert not image_has_visual_detail(image)


def test_normal_dark_interface_with_controls_has_visual_detail() -> None:
    image = QImage(64, 64, QImage.Format.Format_RGB32)
    image.fill(QColor(39, 39, 39))
    for x in range(8, 56):
        image.setPixelColor(x, 12, QColor(235, 235, 235))
    for y in range(24, 48):
        image.setPixelColor(20, y, QColor(178, 42, 68))

    assert image_has_visual_detail(image)


@pytest.mark.parametrize("size", [(2560, 1440), (3840, 2160), (800, 600), (1080, 2400)])
def test_model_images_fit_provider_limits_and_keep_aspect(size: tuple[int, int]) -> None:
    width, height = model_image_size(*size)

    assert max(width, height) <= MAXIMUM_EDGE
    assert width * height <= MAXIMUM_PIXELS
    assert width <= size[0]
    assert abs(width / height - size[0] / size[1]) < 0.01
