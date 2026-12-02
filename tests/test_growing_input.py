from PySide6.QtWidgets import QApplication

from cherry.ui.cursor_palette import CursorPalette
from cherry.ui.growing_input import GrowingTextEdit

APP = QApplication.instance() or QApplication([])


def test_box_grows_with_text_and_takes_a_very_long_prompt() -> None:
    box = GrowingTextEdit()
    box.resize(500, 100)
    box.show()
    short = box.height()
    long_prompt = "word " * 20_000  # far more than any prompt we expect
    box.setPlainText(long_prompt)

    assert box.height() > short
    assert box.toPlainText() == long_prompt


def test_enter_sends_and_shift_enter_adds_a_line() -> None:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    box = GrowingTextEdit(submit_on_enter=True, minimum_lines=1)
    sent = []
    box.submitted.connect(lambda: sent.append(True))
    box.setPlainText("hello")
    plain = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    shifted = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    box.keyPressEvent(shifted)
    assert sent == [] and "\n" in box.toPlainText()
    box.keyPressEvent(plain)
    assert sent == [True]


def test_cursor_palette_sends_multiline_text() -> None:
    palette = CursorPalette()
    received = []
    palette.submitted.connect(received.append)
    palette.prompt_input.setPlainText("line one\nline two " + "x" * 5000)
    palette._submit()
    assert received and received[0].startswith("line one\nline two")
    assert palette.prompt_input.toPlainText() == ""
