from PySide6.QtCore import QEvent, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QStackedLayout, QVBoxLayout, QWidget

from kiosk.config import Config
from kiosk.core.branding import PRODUCT_NAME, WINDOWS_ICON
from kiosk.updates.storage import load, write, UpdateError


TITLES = {
    "ru": ("Свернуть", "Развернуть", "Восстановить", "Закрыть", "Управление"),
    "en": ("Minimize", "Maximize", "Restore", "Close", "Management"),
    "de": ("Minimieren", "Maximieren", "Wiederherstellen", "Schließen", "Verwaltung"),
}


def fitted(bounds, saved):
    if (isinstance(saved, list) and len(saved) == 4 and all(type(n) is int and -100000 < n < 100000 for n in saved)
            and saved[2] >= 480 and saved[3] >= 340):
        frame = QRect(*saved)
        for area in bounds:
            if area.contains(frame.center()):
                frame.setSize(frame.size().boundedTo(area.size()))
                frame.moveLeft(min(max(frame.left(), area.left()), area.right() + 1 - frame.width()))
                frame.moveTop(min(max(frame.top(), area.top()), area.bottom() + 1 - frame.height()))
                return frame
    area = bounds[0]
    frame = QRect(0, 0, min(1120, max(480, area.width() - 96)), min(780, max(340, area.height() - 72)))
    frame.moveCenter(area.center())
    return frame


class CaptionButton(QPushButton):
    def __init__(self, names, action, callback):
        super().__init__()
        self.names = names
        self.setFixedSize(46, 38)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.set_action(action)
        self.clicked.connect(callback)

    def set_action(self, action):
        self.action = action
        self.setAccessibleName(self.names[action])
        self.setToolTip(self.names[action])
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        hover = self.underMouse() or self.isDown()
        close = self.action == 3 and hover
        if hover:
            color = ("#a21528" if self.isDown() else "#c42136") if close else ("#ccd6f1" if self.isDown() else "#e2e8f7")
            painter.fillRect(self.rect(), QColor(color))
        if self.hasFocus():
            painter.setPen(QPen(QColor("#ffffff" if close else "#4f46e5"), 2))
            painter.drawRect(self.rect().adjusted(2, 2, -3, -3))
        painter.setPen(QPen(QColor("#ffffff" if close else "#172033"), 1.2))
        painter.translate(self.width() // 2, self.height() // 2)
        if self.action == 0:
            painter.drawLine(-5, 0, 5, 0)
        elif self.action == 1:
            painter.drawRect(-5, -5, 10, 10)
        elif self.action == 2:
            painter.drawRect(-5, -3, 8, 8)
            painter.drawLine(-3, -4, -3, -5)
            painter.drawLine(-3, -5, 5, -5)
            painter.drawLine(5, -5, 5, 3)
            painter.drawLine(5, 3, 4, 3)
        else:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.drawLine(-5, -5, 5, 5)
            painter.drawLine(5, -5, -5, 5)
        painter.end()


class Opening(QWidget):
    def __init__(self, owner, language):
        super().__init__(owner)
        self.setObjectName("axisOpening")
        self.setStyleSheet("QWidget#axisOpening{background:#f5f7fb} QLabel{color:#172033}")
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(owner.windowIcon().pixmap(56, 56))
        layout.addWidget(icon, alignment=Qt.AlignmentFlag.AlignCenter)
        messages = {"ru": "Открываем", "en": "Opening", "de": "Start von"}
        message = QLabel(f"{messages[language]} {PRODUCT_NAME}…")
        message.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        layout.addWidget(message)


class TitleBar(QWidget):
    def __init__(self, owner, names):
        super().__init__(owner)
        self.setFixedHeight(42)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 0, 0)
        row.setSpacing(0)
        icon = QLabel()
        icon.setPixmap(owner.windowIcon().pixmap(24, 24))
        title = QLabel(owner.windowTitle())
        title.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        title.setStyleSheet("color:#172033")
        for label in (icon, title):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(label)
            row.addSpacing(9)
        row.addStretch()
        self.toggle = CaptionButton(names, 1, self.switch)
        self.buttons = (CaptionButton(names, 0, owner.showMinimized), self.toggle, CaptionButton(names, 3, owner.close))
        for button in self.buttons:
            row.addWidget(button)

    def switch(self):
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.switch()


class Frame(QWidget):
    closeRequested = Signal()
    stateChanged = Signal()

    def __init__(self, kind, language, profile):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowMinMaxButtonsHint | Qt.WindowType.WindowSystemMenuHint)
        self.kind = kind
        self.language = language
        self.profile = profile
        self.restored = False
        self.resume_maximized = False
        names = TITLES[language]
        self.setWindowTitle(PRODUCT_NAME + ("   ·   " + names[4] if kind == "editor" else ""))
        self.setWindowIcon(QIcon(str(Config.RESOURCE_STATIC_DIR / WINDOWS_ICON)))
        self.setObjectName("axisFrame")
        self.setStyleSheet("QWidget#axisFrame{background:#f5f7fb}")
        self.setMinimumSize(480, 340)
        self.setMouseTracking(True)
        self.column = QVBoxLayout(self)
        self.column.setSpacing(0)
        self.title = TitleBar(self, names)
        self.column.addWidget(self.title)
        self.store = QTimer(self, interval=350, singleShot=True)
        self.store.timeout.connect(self.save)
        app = QApplication.instance()
        app.screenRemoved.connect(self.check_bounds)
        app.screenAdded.connect(self.watch)
        for screen in app.screens():
            self.watch(screen)
        self.refresh()

    def attach_view(self, view):
        if self.kind == "playback":
            self.column.addWidget(view)
            return
        self.layers = QStackedLayout()
        self.layers.setStackingMode(QStackedLayout.StackingMode.StackAll)
        self.column.addLayout(self.layers)
        self.layers.addWidget(Opening(self, self.language))
        self.layers.addWidget(view)

    def reveal_view(self, view):
        if self.kind != "playback" and self.layers.count() > 1:
            cover = self.layers.widget(0)
            self.layers.setCurrentWidget(view)
            self.layers.removeWidget(cover)
            cover.hide()
            cover.deleteLater()

    def watch(self, screen):
        screen.availableGeometryChanged.connect(self.check_bounds)

    def check_bounds(self):
        QTimer.singleShot(100, self.adjust_bounds)

    def adjust_bounds(self):
        if self.isVisible() and self.windowState() == Qt.WindowState.WindowNoState:
            self.setGeometry(fitted(self.bounds(), list(self.geometry().getRect())))

    def bounds(self):
        return [s.availableGeometry() for s in QApplication.screens()]

    def restore(self):
        if self.kind == "playback":
            self.showFullScreen()
            return
        try:
            settings = load(self.profile / "window.json")
        except (OSError, ValueError, UpdateError):
            settings = {}
        if not isinstance(settings, dict):
            settings = {}
        self.setGeometry(fitted(self.bounds(), settings.get("rect")))
        if settings.get("maximized") is True:
            self.showMaximized()
        else:
            self.show()
        self.restored = True

    def save(self):
        if self.restored and not self.isFullScreen() and not self.isMinimized():
            try:
                write(self.profile / "window.json", {"rect": list(self.normalGeometry().getRect()),
                                                    "maximized": self.isMaximized()})
            except (OSError, UpdateError):
                pass

    def switch_fullscreen(self, on):
        if self.kind != "playback":
            if on:
                self.resume_maximized = self.isMaximized()
                self.showFullScreen()
            elif self.resume_maximized:
                self.showMaximized()
            else:
                self.showNormal()

    def refresh(self):
        self.title.setVisible(self.kind != "playback" and not self.isFullScreen())
        self.title.toggle.set_action(2 if self.isMaximized() else 1)
        pad = 0 if self.kind == "playback" or self.isMaximized() or self.isFullScreen() else 5
        self.column.setContentsMargins(pad, pad, pad, pad)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title"):
            self.refresh()
            self.store.start()
            self.stateChanged.emit()
        super().changeEvent(event)

    def moveEvent(self, event):
        self.store.start()
        super().moveEvent(event)

    def resizeEvent(self, event):
        self.store.start()
        super().resizeEvent(event)

    def edge(self, point):
        edge = Qt.Edge
        if self.kind == "playback" or self.isMaximized() or self.isFullScreen():
            return edge(0)
        top = edge.TopEdge if point.y() < 7 else edge.BottomEdge if point.y() >= self.height() - 7 else edge(0)
        side = edge.LeftEdge if point.x() < 7 else edge.RightEdge if point.x() >= self.width() - 7 else edge(0)
        return side | top

    def mouseMoveEvent(self, event):
        edges = self.edge(event.position())
        edge = Qt.Edge
        shape = Qt.CursorShape
        if edges in (edge.LeftEdge, edge.RightEdge):
            self.setCursor(shape.SizeHorCursor)
        elif edges in (edge.TopEdge, edge.BottomEdge):
            self.setCursor(shape.SizeVerCursor)
        elif edges in (edge.TopEdge | edge.LeftEdge, edge.BottomEdge | edge.RightEdge):
            self.setCursor(shape.SizeFDiagCursor)
        elif edges:
            self.setCursor(shape.SizeBDiagCursor)
        else:
            self.unsetCursor()

    def mousePressEvent(self, event):
        edges = self.edge(event.position())
        if edges and event.button() == Qt.MouseButton.LeftButton:
            self.windowHandle().startSystemResize(edges)

    def closeEvent(self, event):
        event.ignore()
        self.closeRequested.emit()
