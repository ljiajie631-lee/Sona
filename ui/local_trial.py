"""Local-only trial of one confirmed write. No native input or host dispatch."""
import time
from PySide6.QtWidgets import QPlainTextEdit


class TrialField(QPlainTextEdit):
    """A purpose-built, non-submitting field. Never bind to a system window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pending = None
        self.textChanged.connect(self.revoke)

    def revoke(self):
        self.pending = None

    def hideEvent(self, event):
        self.revoke()
        super().hideEvent(event)

    def propose(self, text):
        self.revoke()
        if (not isinstance(text, str) or not text.strip() or len(text) > 200
                or not text.isprintable() or self.toPlainText() or not self.isVisible()
                or self.isReadOnly() or not self.isEnabled()):
            raise ValueError("只允许向可见的空白测试框填入一行普通文字。")
        token = object()
        self.pending = token, self.window(), text, time.monotonic() + 30
        return token, text

    def confirm(self, token):
        pending, self.pending = self.pending, None
        if not pending:
            return False
        key, window, text, deadline = pending
        if (token is not key or self.window() is not window or time.monotonic() >= deadline
                or not self.isVisible() or self.toPlainText() or self.isReadOnly()
                or not self.isEnabled()):
            return False
        self.setPlainText(text)
        return self.toPlainText() == text
