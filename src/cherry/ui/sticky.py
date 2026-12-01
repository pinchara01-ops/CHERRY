"""Movable sticky notes that can ring at a chosen time."""

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cherry.desktop.capture import exclude_from_capture
from cherry.runtime.notes import MAXIMUM_TEXT, Note, Notebook
from cherry.ui.movable import Mover, Positions, on_screen

WIDTH, HEIGHT = 240, 190
REMINDERS = (
    ("In 5 minutes", 5),
    ("In 15 minutes", 15),
    ("In 25 minutes", 25),
    ("In 1 hour", 60),
    ("Tomorrow", 24 * 60),
    ("No reminder", None),
)
PLAIN = "#fff0b8"
RINGING = "#ffb3c4"


class StickyNote(QWidget):
    def __init__(self, notebook: Notebook, note: Note, board: "StickyBoard") -> None:
        super().__init__()
        self.notebook = notebook
        self.note = note
        self.board = board
        self.setObjectName("sticky")
        # It takes focus, unlike CHERRY's other boxes, so it can be typed into.
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.resize(WIDTH, HEIGHT)
        self._colour(PLAIN)

        self.title = QLabel()
        self.title.setCursor(Qt.CursorShape.SizeAllCursor)
        remind = QPushButton("⏰")
        remind.setToolTip("Remind me")
        remind.clicked.connect(lambda: self.reminder_menu().exec(remind.mapToGlobal(QPoint())))
        close = QPushButton("×")
        close.setToolTip("Delete this note")
        close.clicked.connect(self.delete)
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        header.addWidget(remind)
        header.addWidget(close)

        self.editor = QPlainTextEdit(note.text)
        self.editor.textChanged.connect(self._edited)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.addLayout(header)
        layout.addWidget(self.editor)
        self.mover = Mover(self, f"note-{note.id}", Positions(), (self.title,))
        self._describe()

    def _colour(self, colour: str) -> None:
        self.setStyleSheet(
            f"#sticky {{ background: {colour}; border: 1px solid #b08a2e; }}"
            f"QPlainTextEdit {{ background: {colour}; color: #2a111d; border: 0;"
            " font: 10.5pt 'Segoe UI'; }"
            "QLabel { color: #5d4a12; font: 600 9pt 'Segoe UI'; }"
            "QPushButton { background: transparent; color: #5d4a12; border: 0;"
            " font: 12pt 'Segoe UI Symbol'; padding: 0 4px; }"
        )

    def _describe(self) -> None:
        when = self.note.due_time()
        self.title.setText(f"Reminder {when:%d %b %H:%M}" if when else "Note")

    def _edited(self) -> None:
        text = self.editor.toPlainText()
        if len(text) > MAXIMUM_TEXT:
            text = text[:MAXIMUM_TEXT]
        self.note.text = text
        self.notebook.save()

    def reminder_menu(self) -> QMenu:
        menu = QMenu(self)
        for label, minutes in REMINDERS:
            menu.addAction(label, lambda minutes=minutes: self.set_reminder(minutes))
        return menu

    def set_reminder(self, minutes: int | None) -> None:
        self.notebook.remind(self.note, minutes)
        self._colour(PLAIN)
        self._describe()

    def ring(self) -> None:
        self._colour(RINGING)
        self.title.setText("Reminder: now!")
        self.show()
        self.raise_()

    def delete(self) -> None:
        self.board.remove(self)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.isVisible():
            self.note.x, self.note.y = self.x(), self.y()
            self.notebook.save()


class StickyBoard(QObject):
    """All the notes on screen."""

    rang = Signal(str)

    def __init__(self, notebook: Notebook, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.notebook = notebook
        self.widgets: dict[str, StickyNote] = {}

    def show_all(self) -> None:
        for note in self.notebook.notes:
            self.show_note(note)

    def hide_all(self) -> None:
        for widget in self.widgets.values():
            widget.hide()

    def show_note(self, note: Note) -> StickyNote:
        widget = self.widgets.get(note.id)
        if widget is None:
            widget = self.widgets[note.id] = StickyNote(self.notebook, note, self)
            screen = QGuiApplication.primaryScreen()
            if note.x is not None and note.y is not None:
                place = QPoint(note.x, note.y)
            elif screen:
                area = screen.availableGeometry()
                offset = 28 * (len(self.widgets) - 1) % 280
                place = QPoint(area.right() - WIDTH - 24 - offset, area.top() + 60 + offset)
            else:
                place = QPoint(40, 40)
            widget.move(on_screen(place, WIDTH, HEIGHT))
        widget.show()
        exclude_from_capture(int(widget.winId()))
        return widget

    def add(self, text: str, minutes: float | None = None) -> StickyNote:
        return self.show_note(self.notebook.add(text, minutes))

    def remove(self, widget: StickyNote) -> None:
        self.notebook.delete(widget.note)
        self.widgets.pop(widget.note.id, None)
        widget.hide()
        widget.deleteLater()

    def check_reminders(self, late_by: float = 0) -> None:
        for note in self.notebook.take_due(late_by):
            self.show_note(note).ring()
            self.rang.emit(note.text)
