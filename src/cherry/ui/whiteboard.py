"""CHERRY's whiteboard: a panel beside the page that draws diagrams as it teaches."""

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from cherry.core.board import Board, BoardKind, Node, layers, outline
from cherry.desktop.capture import exclude_from_capture
from cherry.ui.movable import Mover, Positions

PAPER = QColor("#fff9f5")
INK = QColor("#2a111d")
ACCENT = QColor("#dc3f68")
SOFT = QColor("#ffe3ea")
MUTED = QColor("#7a5563")
MARGIN = 16
GAP = 14
ARROW_GAP = 34
MAXIMUM_COLUMNS = 3
MILLISECONDS_PER_ITEM = 260


@dataclass(frozen=True, slots=True)
class Card:
    box: QRectF
    title: str
    detail: str
    strong: bool = False


@dataclass(frozen=True, slots=True)
class Link:
    points: tuple[QPointF, ...]
    label: str = ""
    arrow: bool = True


def _font(size: int, bold: bool = False) -> QFont:
    return QFont("Segoe UI", size, QFont.Weight.DemiBold if bold else QFont.Weight.Normal)


def _text_height(text: str, font: QFont, width: float) -> int:
    if not text:
        return 0
    flags = int(Qt.TextFlag.TextWordWrap)
    return QFontMetrics(font).boundingRect(0, 0, max(20, int(width)), 2000, flags, text).height()


def _card(node: Node, x: float, y: float, width: float, strong: bool = False) -> Card:
    inner = width - 20
    height = 18 + _text_height(node.label, _font(10, True), inner)
    height += _text_height(node.detail, _font(9), inner)
    return Card(QRectF(x, y, width, max(40, height)), node.label, node.detail, strong)


def _flow(board: Board, width: float) -> tuple[list, float]:
    rows: list[list[Node]] = []
    for row in layers(board):
        rows.extend(
            row[start : start + MAXIMUM_COLUMNS]
            for start in range(0, len(row), MAXIMUM_COLUMNS)
        )
    cards: dict[str, Card] = {}
    items: list = []
    y = float(MARGIN)
    for row in rows:
        card_width = (width - 2 * MARGIN - GAP * (len(row) - 1)) / len(row)
        if len(row) == 1:
            card_width = min(card_width, width * 0.7)
        used = card_width * len(row) + GAP * (len(row) - 1)
        x = (width - used) / 2
        placed = []
        for node in row:
            card = _card(node, x, y, card_width)
            cards[node.id] = card
            placed.append(card)
            x += card_width + GAP
        items.extend(placed)
        y += max(card.box.height() for card in placed) + ARROW_GAP
    links = []
    for edge in board.edges:
        source, target = cards[edge.source].box, cards[edge.target].box
        if target.top() > source.bottom():
            start = QPointF(source.center().x(), source.bottom())
            end = QPointF(target.center().x(), target.top())
        elif target.left() > source.right():
            start = QPointF(source.right(), source.center().y())
            end = QPointF(target.left(), target.center().y())
        else:
            start = QPointF(source.left(), source.center().y())
            end = QPointF(target.right(), target.center().y())
        links.append(Link((start, end), edge.label))
    return items + links, y - ARROW_GAP + MARGIN


def _timeline(board: Board, width: float) -> tuple[list, float]:
    items: list = []
    y = float(MARGIN)
    rail = MARGIN + 8
    previous: QPointF | None = None
    for node in board.nodes:
        card = _card(node, rail + 24, y, width - rail - 24 - MARGIN)
        dot = QPointF(rail, card.box.center().y())
        if previous:
            items.append(Link((previous, dot), arrow=False))
        items.append(Link((dot, QPointF(card.box.left(), dot.y())), arrow=False))
        items.append(card)
        previous = dot
        y = card.box.bottom() + GAP
    return items, y + MARGIN - GAP


def _mindmap(board: Board, width: float) -> tuple[list, float]:
    items: list = []
    cards: dict[str, Card] = {}
    y = float(MARGIN)
    for node, level, parent in outline(board):
        indent = MARGIN + min(level, 4) * 30
        card = _card(node, indent, y, width - indent - MARGIN, strong=level == 0)
        if parent:
            above = cards[parent].box
            spine = above.left() + 14
            items.append(
                Link(
                    (
                        QPointF(spine, above.bottom()),
                        QPointF(spine, card.box.center().y()),
                        QPointF(card.box.left(), card.box.center().y()),
                    ),
                    arrow=False,
                )
            )
        cards[node.id] = card
        items.append(card)
        y = card.box.bottom() + 10
    return items, y + MARGIN - 10


def _scene(board: Board, width: float) -> tuple[list, float]:
    """The parts of a 3D scene as a list; the shapes themselves open in the browser."""

    items: list = []
    y = float(MARGIN)
    intro = Node("scene", "3D scene: " + board.title, "Opens in your browser to turn and zoom")
    card = _card(intro, MARGIN, y, width - 2 * MARGIN, strong=True)
    items.append(card)
    y = card.box.bottom() + GAP
    for solid in board.solids:
        node = Node(solid.id, solid.label or solid.shape, solid.detail or solid.shape)
        card = _card(node, MARGIN, y, width - 2 * MARGIN)
        items.append(card)
        y = card.box.bottom() + 10
    return items, y + MARGIN - 10


def arrange(board: Board, width: float) -> tuple[list, float]:
    """Drawing items in the order they appear, and the height they need."""

    if board.kind is BoardKind.FLOW:
        return _flow(board, width)
    if board.kind is BoardKind.TIMELINE:
        return _timeline(board, width)
    if board.kind is BoardKind.MINDMAP:
        return _mindmap(board, width)
    if board.kind is BoardKind.SCENE:
        return _scene(board, width)
    if board.kind is BoardKind.BAR:
        return list(board.points), MARGIN * 2 + len(board.points) * 44
    return list(board.points), 300


class BoardCanvas(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.board: Board | None = None
        self.items: list = []
        self.progress = 1.0
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(QEasingCurve.Type.Linear)
        self._animation.valueChanged.connect(self._advance)

    def show_board(self, board: Board, width: int) -> None:
        self.board = board
        self.items, height = arrange(board, width)
        self.setFixedSize(width, int(height))
        self._animation.stop()
        self._animation.setDuration(MILLISECONDS_PER_ITEM * max(1, len(self.items)))
        self._animation.start()

    def _advance(self, value) -> None:
        self.progress = float(value)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        if not self.board:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.board.kind is BoardKind.BAR:
            self._paint_bars(painter)
        elif self.board.kind is BoardKind.LINE:
            self._paint_line(painter)
        else:
            # Links go underneath so they never cross out the writing.
            ordered = sorted(
                enumerate(self.items), key=lambda pair: isinstance(pair[1], Card)
            )
            for index, item in ordered:
                shown = self._shown(index, len(self.items))
                if shown <= 0:
                    continue
                painter.setOpacity(shown)
                if isinstance(item, Card):
                    self._paint_card(painter, item)
                else:
                    self._paint_link(painter, item)

    def _shown(self, index: int, count: int) -> float:
        return min(1.0, max(0.0, self.progress * count - index))

    def _paint_card(self, painter: QPainter, card: Card) -> None:
        painter.setPen(QPen(ACCENT, 1.6))
        painter.setBrush(ACCENT if card.strong else SOFT)
        painter.drawRoundedRect(card.box, 9, 9)
        inner = card.box.adjusted(10, 8, -10, -8)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter)
        painter.setPen(PAPER if card.strong else INK)
        painter.setFont(_font(10, True))
        painter.drawText(inner, flags, card.title)
        if card.detail:
            offset = _text_height(card.title, _font(10, True), inner.width())
            painter.setPen(PAPER if card.strong else MUTED)
            painter.setFont(_font(9))
            painter.drawText(inner.adjusted(0, offset, 0, 0), flags, card.detail)

    def _paint_link(self, painter: QPainter, link: Link) -> None:
        painter.setPen(QPen(ACCENT, 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(list(link.points)))
        start, end = link.points[-2], link.points[-1]
        if link.arrow:
            direction = end - start
            length = max(1.0, (direction.x() ** 2 + direction.y() ** 2) ** 0.5)
            unit = direction / length
            side = QPointF(-unit.y(), unit.x())
            base = end - unit * 10
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ACCENT)
            painter.drawPolygon(QPolygonF([end, base + side * 5, base - side * 5]))
        if link.label:
            middle = (start + end) / 2
            painter.setFont(_font(8))
            metrics = QFontMetrics(_font(8))
            chip = QRectF(0, 0, metrics.horizontalAdvance(link.label) + 10, metrics.height() + 2)
            chip.moveCenter(middle)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(PAPER)
            painter.drawRoundedRect(chip, 5, 5)
            painter.setPen(MUTED)
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, link.label)

    def _value(self, value: float) -> str:
        return f"{value:g} {self.board.unit}".strip()

    def _paint_bars(self, painter: QPainter) -> None:
        points = self.board.points
        largest = max((abs(point.value) for point in points), default=0) or 1
        label_width = self.width() * 0.34
        room = self.width() - label_width - 2 * MARGIN - 80
        for index, point in enumerate(points):
            shown = self._shown(index, len(points))
            y = MARGIN + index * 44
            painter.setPen(INK)
            painter.setFont(_font(9, True))
            painter.drawText(
                QRectF(MARGIN, y, label_width - 8, 34),
                int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter),
                point.label,
            )
            length = room * abs(point.value) / largest * shown
            bar = QRectF(MARGIN + label_width, y + 6, max(2.0, length), 22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ACCENT)
            painter.drawRoundedRect(bar, 5, 5)
            if shown >= 1:
                painter.setPen(MUTED)
                painter.setFont(_font(9))
                painter.drawText(
                    QRectF(bar.right() + 8, y + 6, 90, 22),
                    int(Qt.AlignmentFlag.AlignVCenter),
                    self._value(point.value),
                )

    def _paint_line(self, painter: QPainter) -> None:
        points = self.board.points
        values = [point.value for point in points]
        low, high = min(0.0, *values), max(0.0, *values)
        spread = (high - low) or 1
        area = QRectF(MARGIN + 20, 30, self.width() - 2 * MARGIN - 40, self.height() - 90)
        step = area.width() / max(1, len(points) - 1)

        def place(index: int, value: float) -> QPointF:
            x = area.left() + index * step if len(points) > 1 else area.center().x()
            return QPointF(x, area.bottom() - (value - low) / spread * area.height())

        painter.setPen(QPen(MUTED, 1))
        zero = place(0, 0).y()
        painter.drawLine(QPointF(area.left(), zero), QPointF(area.right(), zero))
        previous = None
        for index, point in enumerate(points):
            if self._shown(index, len(points)) <= 0:
                break
            here = place(index, point.value)
            if previous:
                painter.setPen(QPen(ACCENT, 3))
                painter.drawLine(previous, here)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ACCENT)
            painter.drawEllipse(here, 5, 5)
            painter.setPen(INK)
            painter.setFont(_font(8, True))
            painter.drawText(
                QRectF(here.x() - 45, here.y() - 24, 90, 16),
                Qt.AlignmentFlag.AlignCenter,
                self._value(point.value),
            )
            painter.setPen(MUTED)
            painter.setFont(_font(8))
            painter.drawText(
                QRectF(here.x() - step / 2, area.bottom() + 10, max(50.0, step), 44),
                int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter),
                point.label,
            )
            previous = here


class Whiteboard(QWidget):
    """Never takes focus, so the page being studied stays the active window."""

    next_requested = Signal()
    scene_requested = Signal()

    def __init__(self, positions: Positions | None = None) -> None:
        super().__init__()
        self.setObjectName("whiteboard")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(
            "#whiteboard { background: #fff9f5; border: 2px solid #dc3f68; }"
            "QScrollArea, #page { background: #fff9f5; border: 0; }"
            "QLabel { color: #2a111d; font: 10pt 'Segoe UI'; }"
            "#title { font: 600 13pt 'Segoe UI'; }"
            "QPushButton { background: #dc3f68; color: #fff4ec; border: 0;"
            " border-radius: 8px; padding: 7px 16px; font: 600 10pt 'Segoe UI'; }"
            "QPushButton:hover { background: #a82346; }"
        )
        self._full_height = 0
        self.scene_open = False

        self.title = QLabel()
        self.title.setObjectName("title")
        self.title.setWordWrap(True)
        self.folded = False
        self.fold_button = QPushButton("–")
        self.fold_button.setToolTip("Fold the whiteboard out of the way")
        self.fold_button.clicked.connect(lambda: self.set_folded(not self.folded))
        close_button = QPushButton("×")
        close_button.clicked.connect(self.hide)
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        header.addWidget(self.fold_button)
        header.addWidget(close_button)

        self.canvas = BoardCanvas()
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        self.explanation.setContentsMargins(MARGIN, 4, MARGIN, 12)
        page = QWidget()
        page.setObjectName("page")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.addWidget(self.canvas)
        page_layout.addWidget(self.explanation)
        page_layout.addStretch()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(page)

        self.next_button = QPushButton("Next  →")
        self.next_button.clicked.connect(self.next_requested)
        self.scene_button = QPushButton("Open 3D view")
        self.scene_button.setToolTip("Turn and zoom this scene in your browser")
        self.scene_button.clicked.connect(self.scene_requested)
        self.scene_button.hide()
        footer = QHBoxLayout()
        hint = self.hint = QLabel("Ctrl+Alt+Space to ask a question")
        hint.setStyleSheet("color: #7a5563; font: 9pt 'Segoe UI';")
        footer.addWidget(hint)
        footer.addStretch()
        footer.addWidget(self.scene_button)
        footer.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addWidget(self.scroll, 1)
        layout.addLayout(footer)
        self.mover = Mover(self, "whiteboard", positions, (self.title,))

    def set_folded(self, folded: bool) -> None:
        """Shrink to the title bar, or open out again."""

        if folded and not self.folded:
            self._full_height = self.height()
        self.folded = folded
        for widget in (self.scroll, self.hint, self.next_button):
            widget.setVisible(not folded)
        self.scene_button.setVisible(not folded and self.scene_open)
        self.fold_button.setText("□" if folded else "–")
        self.layout().activate()  # forget the hidden widgets' minimum size first
        height = self.layout().minimumSize().height() if folded else self._full_height
        self.resize(self.width(), height or self.height())

    def present(self, board: Board, explanation: str, area, on_left: bool) -> None:
        """Dock to one side of `area`, the screen's usable logical rectangle."""

        width = max(420, min(580, int(area.width() * 0.4)))
        height = area.height() - 90
        x = area.left() + 12 if on_left else area.right() - width - 12
        self.scene_open = board.kind is BoardKind.SCENE
        self.set_folded(False)
        self.setGeometry(x, area.top() + 12, width, height)
        self.mover.restore()
        self.title.setText(board.title)
        self.canvas.show_board(board, width - 44)
        self.explanation.setText(explanation)
        self.explanation.setFixedWidth(width - 44)
        # Reserve the wrapped height, or a long lesson is squeezed up over the diagram.
        self.explanation.setMinimumHeight(self.explanation.heightForWidth(width - 44))
        self.scroll.verticalScrollBar().setValue(0)
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
