from PySide6.QtCore import Qt
from PySide6.QtGui import QImage


def image_has_visual_detail(image: QImage) -> bool:
    """Reject uniform GPU surfaces while preserving normal dark application UIs."""

    if image.isNull():
        return False
    sample = image.convertToFormat(QImage.Format.Format_RGB32).scaled(
        64,
        64,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    luminance_min = 255
    luminance_max = 0
    quantized_colors: set[tuple[int, int, int]] = set()
    for y in range(sample.height()):
        for x in range(sample.width()):
            color = sample.pixelColor(x, y)
            luminance = (color.red() * 54 + color.green() * 183 + color.blue() * 19) // 256
            luminance_min = min(luminance_min, luminance)
            luminance_max = max(luminance_max, luminance)
            quantized_colors.add((color.red() // 16, color.green() // 16, color.blue() // 16))
    return luminance_max - luminance_min >= 12 and len(quantized_colors) >= 3
