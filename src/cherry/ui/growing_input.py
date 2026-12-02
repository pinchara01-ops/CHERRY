"""A text box that grows as you type, then scrolls, like a chat box.

There is no limit on how much can be typed or pasted; only the box's height is bounded.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QTextEdit

MINIMUM_LINES = 3
SHARE_OF_SCREEN = 0.5


class GrowingTextEdit(QTextEdit):
    submitted = Signal()
    """Emitted on Enter when submit_on_enter is set; Shift+Enter adds a new line."""

    def __init__(self, submit_on_enter: bool = False, minimum_lines: int = MINIMUM_LINES) -> None:
        super().__init__()
        self.submit_on_enter = submit_on_enter
        self.minimum_lines = minimum_lines
        self.setAcceptRichText(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.textChanged.connect(self.fit)
        self.fit()

    def _limits(self) -> tuple[int, int]:
        frame = int(self.document().documentMargin() * 2) + 2 * self.frameWidth() + 4
        line = self.fontMetrics().lineSpacing()
        screen = self.screen() or QGuiApplication.primaryScreen()
        tallest = int(screen.availableGeometry().height() * SHARE_OF_SCREEN) if screen else 400
        return line * self.minimum_lines + frame, max(tallest, line * self.minimum_lines + frame)

    def fit(self) -> None:
        self.document().setTextWidth(max(1, self.viewport().width()))
        wanted = int(self.document().size().height()) + 2 * self.frameWidth() + 4
        smallest, largest = self._limits()
        self.setFixedHeight(max(smallest, min(largest, wanted)))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.fit()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if self.submit_on_enter and enter and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitted.emit()
            return
        super().keyPressEvent(event)
