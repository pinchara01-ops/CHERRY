"""CHERRY's written instructions: scrollable, movable and kept away from the target.

Menus and drop-downs open next to whatever was clicked, so the panel docks in the
screen corner farthest from the control being pointed at.
"""

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from cherry.desktop.capture import exclude_from_capture
from cherry.runtime.links import as_rich_text, find_links, site_name

WIDTH = 380
MINIMUM_HEIGHT = 120
MAXIMUM_HEIGHT = 340
MARGIN = 16
# Room left around a target for the menus that open from it.
CLEARANCE = 320


def dock_position(area: QRect, size: tuple[int, int], target: QPoint | None) -> QPoint:
    """Top-left of the corner farthest from the target; bottom right without one."""

    width, height = size
    left, top = area.left() + MARGIN, area.top() + MARGIN
    right = area.right() - width - MARGIN
    # The Stop button lives at the bottom centre, so corners never collide with it.
    bottom = area.bottom() - height - MARGIN
    corners = [QPoint(right, bottom), QPoint(left, bottom), QPoint(right, top), QPoint(left, top)]
    if target is None:
        return corners[0]

    def distance(corner: QPoint) -> float:
        centre = corner + QPoint(width // 2, height // 2)
        return (centre.x() - target.x()) ** 2 + (centre.y() - target.y()) ** 2

    # Prefer the bottom corners unless the target is down there.
    far = max(corners, key=distance)
    for corner in corners[:2]:
        if distance(corner) >= distance(far) * 0.6:
            return corner
    return far


def _menu_room(target: QPoint) -> QRect:
    """Where a menu opened from the target is likely to appear."""

    return QRect(target.x() - 40, target.y() - 20, CLEARANCE, CLEARANCE)


class InstructionPanel(QWidget):
    """Never takes focus, so reading or scrolling it does not disturb the app."""

    open_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("instructions")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(
            "#instructions { background: #2a111d; border: 2px solid #ff6b8a; }"
            "QScrollArea, #body { background: #2a111d; border: 0; }"
            "QLabel { color: #fff4ec; font: 10.5pt 'Segoe UI'; }"
            "#heading { color: #ffb3c4; font: 600 11pt 'Segoe UI'; }"
            "QPushButton { background: #dc3f68; color: #fff4ec; border: 0;"
            " border-radius: 7px; padding: 3px 11px; font: 600 11pt 'Segoe UI'; }"
            "QScrollBar:vertical { background: #421829; width: 12px; }"
            "QScrollBar::handle:vertical { background: #ff6b8a; border-radius: 5px;"
            " min-height: 28px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self._drag_from: QPoint | None = None
        self._moved_to: QPoint | None = None

        self.heading = QLabel()
        self.heading.setObjectName("heading")
        self.heading.setWordWrap(True)
        close_button = QPushButton("×")
        close_button.clicked.connect(self.hide)
        header = QHBoxLayout()
        header.addWidget(self.heading, 1)
        header.addWidget(close_button, 0, Qt.AlignmentFlag.AlignTop)

        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        # Clicks are routed through CHERRY, so every link passes the same check.
        self.text.setOpenExternalLinks(False)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.text.linkActivated.connect(self.open_requested)
        self.plain_text = ""
        self.link = ""
        body = QWidget()
        body.setObjectName("body")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 8, 0)
        body_layout.addWidget(self.text)
        body_layout.addStretch()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 10, 12)
        layout.addLayout(header)
        layout.addWidget(self.scroll, 1)
        self.question = QLabel()
        self.question.setWordWrap(True)
        self.open_button = QPushButton("Yes, open it")
        self.open_button.clicked.connect(lambda: self.open_requested.emit(self.link))
        self.skip_button = QPushButton("No thanks")
        self.skip_button.clicked.connect(self.dismiss_link)
        answers = QHBoxLayout()
        answers.addWidget(self.open_button)
        answers.addWidget(self.skip_button)
        answers.addStretch()
        layout.addWidget(self.question)
        layout.addLayout(answers)

    def present(self, heading: str, text: str, target: QPoint | None = None) -> None:
        screen = (
            (QGuiApplication.screenAt(target) if target else None)
            or QGuiApplication.primaryScreen()
        )
        if not screen:
            return
        self.heading.setText(heading)
        self.plain_text = text
        self.text.setText(as_rich_text(text))
        links = find_links(text)
        self.link = links[0] if links else ""
        for widget in (self.question, self.open_button, self.skip_button):
            widget.setVisible(bool(self.link))
        if self.link:
            self.question.setText(f"Shall I open {site_name(self.link)} for you?")
        extra = 70 if self.link else 0
        text_width = WIDTH - 58
        self.text.setFixedWidth(text_width)
        needed = self.text.heightForWidth(text_width)
        # Reserve the wrapped height, so long text scrolls instead of being squeezed.
        self.text.setMinimumHeight(needed)
        height = max(MINIMUM_HEIGHT, min(MAXIMUM_HEIGHT, needed + 76)) + extra
        self.setFixedSize(WIDTH, height)
        position = dock_position(screen.availableGeometry(), (WIDTH, height), target)
        if self._moved_to is not None:
            chosen = QRect(self._moved_to, QSize(WIDTH, height))
            if target is None or not chosen.intersects(_menu_room(target)):
                position = self._moved_to
        self.move(position)
        self.scroll.verticalScrollBar().setValue(0)
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()

    def dismiss_link(self) -> None:
        self.link = ""
        for widget in (self.question, self.open_button, self.skip_button):
            widget.hide()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is not None:
            self.move(event.globalPosition().toPoint() - self._drag_from)
            self._moved_to = self.pos()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        del event
        self._drag_from = None
