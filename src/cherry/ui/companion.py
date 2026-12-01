"""The character that sits in the bottom corner, above the taskbar.

It shows the user's own sprite frames when a character folder is chosen, and a
simple drawn cherry until then. Dragging and dropping work as on the pill.
"""

from collections.abc import Callable
from math import sin
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu

from cherry.ui.pill import BUSY_COLOURS, CherryPill, PillState
from cherry.ui.sprites import Character, load_character

SIZE = 112
EDGE = 8
CHERRY = QColor("#cf2e5b")
DARK = QColor("#7d1436")
LEAF = QColor("#6bbf59")


class Companion(CherryPill):
    def __init__(self, store: Path | None = None, character_folder: str = "") -> None:
        super().__init__(store)
        self.menu_builder: Callable[[QMenu], None] | None = None
        self.character = Character()
        self._tick_count = 0
        self.set_character(character_folder)
        self.setToolTip("CHERRY: click for features, drag me, or drop a file on me")
        self._restart_animation()

    def set_character(self, folder: str) -> None:
        self.character = load_character(Path(folder)) if folder else Character()
        self._restart_animation()
        self.update()

    def _restart_animation(self) -> None:
        # Idle breathes too, so the corner never looks frozen.
        rate = self.character.frames_per_second if self.character.frames else 12
        self._animation.start(max(33, 1000 // rate))

    def set_state(self, state: PillState) -> None:
        if state is not self.state:
            self.state = state
            self._tick_count = 0
            self.update()

    def _tick(self) -> None:
        self._tick_count += 1
        self._phase += 0.18
        if self.isVisible():
            self.update()

    # --- placement ------------------------------------------------------

    def summon(self) -> None:
        if self._anchor is None:
            screen = QGuiApplication.primaryScreen()
            if not screen:
                return
            area = screen.availableGeometry()  # excludes the taskbar
            self._anchor = QPoint(
                area.right() - SIZE // 2 - EDGE, area.bottom() - SIZE // 2 - EDGE // 2
            )
        super().summon()

    def _layout(self) -> None:
        anchor = self._anchor or QPoint(0, 0)
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        position = anchor - QPoint(SIZE // 2, SIZE // 2)
        if screen:
            area = screen.availableGeometry()
            position.setX(max(area.left(), min(position.x(), area.right() - SIZE + 1)))
            position.setY(max(area.top(), min(position.y(), area.bottom() - SIZE + 1)))
        self.setFixedSize(SIZE, SIZE)
        self.move(position)
        self.update()

    # --- clicking opens the features ------------------------------------

    def set_expanded(self, expanded: bool) -> None:
        del expanded  # The character does not grow into buttons.

    def button_at(self, y: int) -> int | None:
        del y
        return None

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        if self.menu_builder:
            self.menu_builder(menu)
        else:
            for _symbol, label, signal in self.BUTTONS:
                menu.addAction(label.capitalize(), getattr(self, signal).emit)
        return menu

    def show_menu(self) -> None:
        self._menu = self.build_menu()
        size = self._menu.sizeHint()
        corner = self.mapToGlobal(QPoint(0, 0))
        self._menu.popup(QPoint(corner.x() + SIZE - size.width(), corner.y() - size.height()))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        clicked = (
            event.button() == Qt.MouseButton.LeftButton
            and self._press is not None
            and not self._dragged
        )
        if clicked:
            self._press = None
            self.show_menu()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        del event
        self.show_menu()

    # --- drawing --------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        picture = self.character.frame(self.state.value, self._tick_count)
        if picture:
            fitted = picture.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            # Feet stay on the bottom edge whatever the picture's shape.
            target = QRectF(
                (self.width() - fitted.width()) / 2,
                self.height() - fitted.height(),
                fitted.width(),
                fitted.height(),
            )
            painter.drawPixmap(target, picture, QRectF(picture.rect()))
            return
        self._paint_placeholder(painter)

    def _paint_placeholder(self, painter: QPainter) -> None:
        busy = self.state is not PillState.IDLE
        lift = sin(self._phase * (2.4 if busy else 1.0)) * (4 if busy else 2)
        body = QRectF(22, 40 + lift, 68, 64)
        stem = QPainterPath(QPointF(56, body.top() + 6))
        stem.cubicTo(QPointF(54, 24 + lift), QPointF(66, 14 + lift), QPointF(80, 12 + lift))
        painter.setPen(QPen(DARK, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(stem)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(LEAF)
        painter.drawEllipse(QRectF(72, 6 + lift, 26, 14))
        painter.setPen(QPen(BUSY_COLOURS.get(self.state, QColor("#ffffff")), 3))
        painter.setBrush(CHERRY)
        painter.drawEllipse(body)
        painter.setPen(QPen(QColor("#fff4ec"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(QColor("#fff4ec"))
        eye_y = body.top() + 24
        if self.state in (PillState.HAPPY, PillState.OFFERING):
            painter.drawArc(QRectF(38, eye_y - 2, 10, 10), 20 * 16, 140 * 16)  # a wink
            painter.drawEllipse(QRectF(65, eye_y, 6, 8))
        else:
            for x in (40, 65):
                painter.drawEllipse(QRectF(x, eye_y, 6, 8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        mouth = QRectF(46, eye_y + 14, 20, 14)
        if self.state is PillState.SPEAKING and self._tick_count % 4 < 2:
            painter.setBrush(DARK)
            painter.drawEllipse(QRectF(50, eye_y + 19, 12, 11))
        elif self.state is PillState.ERROR:
            painter.drawArc(mouth.translated(0, 8), 30 * 16, 120 * 16)
        else:
            painter.drawArc(mouth, 200 * 16, 140 * 16)
