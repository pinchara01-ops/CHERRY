"""The shelf along the bottom of the screen: drop things on it, then sweep them up."""

import base64
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from cherry.desktop.capture import exclude_from_capture
from cherry.runtime.attachments import attach_file
from cherry.runtime.shelf import Kind, ShelfItem, ShelfStore
from cherry.ui.movable import Mover, Positions

HEIGHT = 190
CARD_WIDTH, CARD_HEIGHT = 170, 112
LONGEST_SIDE = 1280
PICTURES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}


def picture_url(image: QImage) -> str | None:
    """A JPEG data URL no larger than the shelf needs."""

    if image.isNull():
        return None
    if max(image.width(), image.height()) > LONGEST_SIDE:
        image = image.scaled(
            LONGEST_SIDE,
            LONGEST_SIDE,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "JPEG", 85):
        return None
    return "data:image/jpeg;base64," + base64.b64encode(bytes(data)).decode("ascii")


def picture_from_url(url: str) -> QImage:
    try:
        return QImage.fromData(base64.b64decode(url.split(",", 1)[1]))
    except (ValueError, IndexError):
        return QImage()


class Card(QWidget):
    def __init__(self, item: ShelfItem, panel: "ShelfPanel") -> None:
        super().__init__()
        self.item = item
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedSize(CARD_WIDTH, CARD_HEIGHT)
        self.setToolTip("Click to copy")
        remove = QPushButton("×")
        remove.setFixedSize(22, 22)
        remove.clicked.connect(lambda: panel.remove(item.id))
        kind = QLabel(item.kind.value.capitalize())
        kind.setObjectName("kind")
        top = QHBoxLayout()
        top.addWidget(kind, 1)
        top.addWidget(remove)
        body = QLabel()
        body.setWordWrap(True)
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        if item.kind is Kind.IMAGE:
            body.setPixmap(
                QPixmap.fromImage(picture_from_url(item.content)).scaled(
                    CARD_WIDTH - 16,
                    CARD_HEIGHT - 40,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            body.setText(item.title if item.title != item.content[:60] else item.content[:120])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 4, 6)
        layout.addLayout(top)
        layout.addWidget(body, 1)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        clipboard = QApplication.clipboard()
        if self.item.kind is Kind.IMAGE:
            clipboard.setImage(picture_from_url(self.item.content))
        else:
            clipboard.setText(self.item.content)


class ShelfPanel(QWidget):
    sweep_requested = Signal()
    snip_requested = Signal()
    clear_requested = Signal()
    problem = Signal(str)

    def __init__(self, store: ShelfStore, positions: Positions | None = None) -> None:
        super().__init__()
        self.store = store
        self.setObjectName("shelf")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAcceptDrops(True)
        self.setStyleSheet(
            "#shelf { background: #2a111d; border: 2px solid #ff6b8a; }"
            "QScrollArea, #row { background: #2a111d; border: 0; }"
            "#card { background: #fff9f5; border-radius: 8px; }"
            "#card QPushButton { padding: 0; font: 600 11pt 'Segoe UI'; }"
            "#card QLabel { color: #2a111d; font: 9pt 'Segoe UI'; }"
            "#card #kind { color: #a82346; font: 600 8.5pt 'Segoe UI'; }"
            "#heading { color: #ffb3c4; font: 600 10.5pt 'Segoe UI'; }"
            "#empty { color: #d3a9b6; font: 10pt 'Segoe UI'; }"
            "QPushButton { background: #dc3f68; color: #fff4ec; border: 0;"
            " border-radius: 7px; padding: 4px 11px; font: 600 9.5pt 'Segoe UI'; }"
        )
        heading = QLabel("Gravity shelf  (drag me)")
        heading.setObjectName("heading")
        header = QHBoxLayout()
        header.addWidget(heading, 1)
        for text, signal in (
            ("+ Snip", self.snip_requested),
            ("Sweep into a report", self.sweep_requested),
            ("Clear", self.clear_requested),
        ):
            button = QPushButton(text)
            button.clicked.connect(signal)
            header.addWidget(button)
        close = QPushButton("×")
        close.clicked.connect(self.hide)
        header.addWidget(close)

        self.row = QWidget()
        self.row.setObjectName("row")
        self.cards = QHBoxLayout(self.row)
        self.cards.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.row)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addWidget(scroll, 1)
        self.mover = Mover(self, "shelf", positions, (heading,))
        self.refresh()

    def refresh(self) -> None:
        while self.cards.count():
            widget = self.cards.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        for item in self.store.items:
            self.cards.addWidget(Card(item, self))
        if not self.store.items:
            empty = QLabel("Drop text, links, pictures or files here, or press + Snip.")
            empty.setObjectName("empty")
            self.cards.addWidget(empty)
        self.cards.addStretch()

    def present(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            width = min(860, area.width() - 40)
            self.resize(width, HEIGHT)
            self.move(QPoint(area.center().x() - width // 2, area.bottom() - HEIGHT - 4))
        self.mover.restore()
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()

    def _attempt(self, add) -> None:
        try:
            add()
        except (OSError, ValueError) as error:
            self.problem.emit(str(error))
        self.refresh()

    def add_text(self, text: str) -> None:
        self._attempt(lambda: self.store.add_text(text))

    def add_image(self, image: QImage, title: str = "Snip") -> None:
        self._attempt(lambda: self.store.add_image(picture_url(image) or "", title))

    def add_file(self, path: Path) -> None:
        if path.suffix.casefold() in PICTURES:
            self.add_image(QImage(str(path)), path.name)
            return

        def add() -> None:
            attachment = attach_file(path)  # refuses secrets and binary files
            self.store.add_text(attachment.content, attachment.name)

        self._attempt(add)

    def remove(self, item_id: str) -> None:
        self.store.remove(item_id)
        self.refresh()

    def accept_drop(self, data) -> None:
        local = [Path(url.toLocalFile()) for url in data.urls() if url.isLocalFile()]
        if local:
            for path in local:
                self.add_file(path)
        elif data.hasImage():
            self.add_image(QImage(data.imageData()), "Dropped picture")
        elif data.urls():
            self.add_text(data.urls()[0].toString())
        elif data.hasText():
            self.add_text(data.text())

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        data = event.mimeData()
        if data.hasUrls() or data.hasText() or data.hasImage():
            # Copy only: nothing dragged here is ever moved or deleted.
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event) -> None:  # noqa: N802
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.accept_drop(event.mimeData())
