import signal
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from history import add_to_history, clear_history, load_history, remove_from_history
from hotkey import GlobalHotkey
from recognizer import TrackResult, listen_and_recognize

COVER_TMP_PATH = Path("/tmp/szazam_cover.jpg")


def make_tray_icon(bg_hex: str = "#0088ff") -> QIcon:
    """Rysuje prostą, wyraźną ikonkę zasobnika (kółko z nutką) bez zewnętrznych plików PNG."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(bg_hex))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(4, 4, 56, 56)

    painter.setPen(QColor("#ffffff"))
    painter.setFont(QFont("sans-serif", 32, QFont.Weight.Bold))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "♪")
    painter.end()

    return QIcon(pixmap)


def send_notification(
    title: str,
    body: str,
    icon_path: Path | None = None,
    timeout_ms: int = 5000,
    actions: list[tuple[str, str]] | None = None,
    on_action=None,
):
    """Wysyła natywne powiadomienie systemowe przez notify-send (z obsługą kliknięcia)."""
    base_cmd = ["notify-send", "-a", "Szazam", "-t", str(timeout_ms)]
    if icon_path and icon_path.exists():
        base_cmd.extend(["-i", str(icon_path)])

    if not actions or on_action is None:
        try:
            subprocess.Popen(
                [*base_cmd, title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            pass
        return

    action_cmd = [*base_cmd]
    for key, label in actions:
        action_cmd.extend(["-A", f"{key}={label}"])
    action_cmd.extend([title, body])

    def _run():
        try:
            res = subprocess.run(
                action_cmd,
                capture_output=True,
                text=True,
                timeout=max(15.0, timeout_ms / 1000.0 + 10.0),
            )
            chosen = res.stdout.strip()
            if chosen:
                on_action(chosen)
            elif res.returncode != 0:
                subprocess.Popen(
                    [*base_cmd, title, body],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    threading.Thread(target=_run, daemon=True).start()


class RecognizeWorker(QThread):
    """Wątek w tle: nagrywa, rozpoznaje i pobiera okładkę bez zamrażania okienka."""

    result_ready = pyqtSignal(object, bytes)
    failed = pyqtSignal(str)

    def __init__(self, duration: float = 7.0):
        super().__init__()
        self.duration = duration

    def run(self):
        try:
            song = listen_and_recognize(duration=self.duration)
            cover_bytes = b""
            if song and song.cover_url:
                try:
                    with urllib.request.urlopen(song.cover_url, timeout=5) as resp:
                        cover_bytes = resp.read()
                except Exception:
                    pass
            self.result_ready.emit(song, cover_bytes)
        except Exception as exc:
            self.failed.emit(str(exc))


class SzazamWindow(QWidget):
    notification_action = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.worker: RecognizeWorker | None = None
        self._is_listening = False
        self.current_song: TrackResult | None = None
        self._quitting = False
        self._tray_hint_shown = False

        self.icon_idle = make_tray_icon("#0088ff")
        self.icon_listening = make_tray_icon("#e52d27")

        self.notification_action.connect(self._handle_notification_action)

        self._build_ui()
        self._setup_tray()
        self._refresh_history(load_history())

        self.hotkey = GlobalHotkey(key="s")
        self.hotkey.triggered.connect(self.start_listening)
        self.hotkey.start()

    def _build_ui(self):
        self.setWindowTitle("Szazam")
        self.setWindowIcon(self.icon_idle)
        self.setFixedWidth(380)
        self.setStyleSheet("""
            QWidget {
                background-color: #14141c;
                color: #f0f0f5;
                font-family: sans-serif;
            }
            QPushButton {
                background-color: #252536;
                border: none;
                border-radius: 8px;
                padding: 10px 14px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #32324a; }
            QPushButton:disabled { color: #666680; background-color: #1c1c28; }
            QPushButton#listenBtn {
                background-color: #0088ff;
                font-size: 15px;
                padding: 12px;
            }
            QPushButton#listenBtn:hover { background-color: #1a96ff; }
            QPushButton#ytBtn { background-color: #cc181e; }
            QPushButton#ytBtn:hover { background-color: #e52d27; }
            QListWidget {
                background-color: #1b1b26;
                border: 1px solid #28283a;
                border-radius: 8px;
                padding: 4px;
                font-size: 12px;
            }
            QListWidget::item {
                padding: 6px 8px;
                border-radius: 5px;
            }
            QListWidget::item:hover { background-color: #262638; }
            QListWidget::item:selected { background-color: #2f2f46; }
        """)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(18, 18, 18, 18)

        self.cover_label = QLabel("♪")
        self.cover_label.setFixedSize(150, 150)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_label.setStyleSheet(
            "background-color: #1e1e2c; border-radius: 12px; font-size: 46px; color: #555570;"
        )
        layout.addWidget(self.cover_label, alignment=Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel("Gotowy do słuchania")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)
        self.title_label.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(self.title_label)

        self.artist_label = QLabel("")
        self.artist_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.artist_label.setWordWrap(True)
        self.artist_label.setStyleSheet("font-size: 13px; color: #a0a0b8;")
        layout.addWidget(self.artist_label)

        self.status_label = QLabel("Kliknij Słuchaj albo wciśnij Lewy Alt + S")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size: 12px; color: #7a7a96;")
        layout.addWidget(self.status_label)

        self.listen_btn = QPushButton("Słuchaj (Alt + S)")
        self.listen_btn.setObjectName("listenBtn")
        self.listen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.listen_btn.clicked.connect(self.start_listening)
        layout.addWidget(self.listen_btn)

        actions_row = QHBoxLayout()
        self.yt_btn = QPushButton("YouTube Music")
        self.yt_btn.setObjectName("ytBtn")
        self.yt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.yt_btn.setEnabled(False)
        self.yt_btn.clicked.connect(self.open_yt_music)
        actions_row.addWidget(self.yt_btn)

        self.copy_btn = QPushButton("Kopiuj")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self.copy_track)
        actions_row.addWidget(self.copy_btn)
        layout.addLayout(actions_row)

        self.auto_open_cb = QCheckBox("Otwieraj automatycznie w YouTube Music")
        self.auto_open_cb.setStyleSheet("font-size: 12px; color: #a0a0b8;")
        layout.addWidget(self.auto_open_cb)

        history_bar = QHBoxLayout()
        history_header = QLabel("Historia (klik: YT Music, prawy klik: opcje)")
        history_header.setStyleSheet("font-size: 11px; color: #7a7a96; margin-top: 6px;")
        history_bar.addWidget(history_header)
        history_bar.addStretch()

        self.clear_history_btn = QPushButton("Wyczyść")
        self.clear_history_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_history_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #8c8ca8; font-size: 11px; padding: 2px 6px; }"
            "QPushButton:hover { color: #ff6b6b; background-color: #252536; }"
            "QPushButton:disabled { color: #454558; }"
        )
        self.clear_history_btn.clicked.connect(self.on_clear_history)
        history_bar.addWidget(self.clear_history_btn)
        layout.addLayout(history_bar)

        self.history_list = QListWidget()
        self.history_list.setFixedHeight(150)
        self.history_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.history_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history_list.itemClicked.connect(self.on_history_clicked)
        self.history_list.customContextMenuRequested.connect(self.on_history_context_menu)
        layout.addWidget(self.history_list)

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self.icon_idle, self)
        self.tray.setToolTip("Szazam — wciśnij Lewy Alt + S")
        self.tray.activated.connect(self.on_tray_activated)

        menu = QMenu()

        listen_action = QAction("Słuchaj teraz (Alt+S)", self)
        listen_action.triggered.connect(self.start_listening)
        menu.addAction(listen_action)

        toggle_action = QAction("Pokaż / Ukryj okno", self)
        toggle_action.triggered.connect(self.toggle_window)
        menu.addAction(toggle_action)

        menu.addSeparator()

        self.tray_yt_action = QAction("Ostatni w YouTube Music", self)
        self.tray_yt_action.setEnabled(False)
        self.tray_yt_action.triggered.connect(self.open_yt_music)
        menu.addAction(self.tray_yt_action)

        quit_action = QAction("Zakończ", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.show()

    def _refresh_history(self, items: list[dict]):
        self.history_list.clear()
        for entry in items:
            label = f"{entry.get('artist', '')} — {entry.get('title', '')}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(entry.get("timestamp", ""))
            self.history_list.addItem(item)
        self.clear_history_btn.setEnabled(len(items) > 0)

    def on_history_clicked(self, item: QListWidgetItem):
        entry = item.data(Qt.ItemDataRole.UserRole) or {}
        url = entry.get("yt_music_url")
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def on_history_context_menu(self, pos):
        item = self.history_list.itemAt(pos)
        if item is None:
            return
        row = self.history_list.row(item)
        entry = item.data(Qt.ItemDataRole.UserRole) or {}

        menu = QMenu(self)
        open_action = QAction("Otwórz w YouTube Music", self)
        open_action.triggered.connect(lambda: self.on_history_clicked(item))
        menu.addAction(open_action)

        copy_action = QAction("Kopiuj nazwę", self)
        copy_action.triggered.connect(
            lambda: QApplication.clipboard().setText(
                f"{entry.get('artist', '')} - {entry.get('title', '')}"
            )
        )
        menu.addAction(copy_action)

        menu.addSeparator()

        delete_action = QAction("Usuń z historii", self)
        delete_action.triggered.connect(
            lambda: self._refresh_history(remove_from_history(row))
        )
        menu.addAction(delete_action)

        menu.exec(self.history_list.mapToGlobal(pos))

    def on_clear_history(self):
        self._refresh_history(clear_history())

    def on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_window()

    def show_window(self):
        self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_window(self):
        if self.isVisible():
            self.hide()
        else:
            self.show_window()

    def _handle_notification_action(self, action: str):
        if action == "yt":
            self.open_yt_music()
        else:
            self.show_window()

    def _notify(
        self,
        title: str,
        body: str,
        icon_path: Path | None = None,
        timeout_ms: int = 5000,
        with_yt_button: bool = False,
    ):
        actions = [("default", "Pokaż Szazam")]
        if with_yt_button:
            actions.append(("yt", "YouTube Music"))
        send_notification(
            title,
            body,
            icon_path=icon_path,
            timeout_ms=timeout_ms,
            actions=actions,
            on_action=self.notification_action.emit,
        )

    def start_listening(self):
        if self._is_listening:
            return
        self._is_listening = True
        self.listen_btn.setEnabled(False)
        self.listen_btn.setText("Słucham...")
        self.status_label.setText("Przechwytuję dźwięk z systemu (7 s)...")
        self.tray.setIcon(self.icon_listening)
        self.tray.setToolTip("Szazam — słucham...")

        if not self.isVisible():
            self._notify("Szazam", "Słucham dźwięku z systemu (7 s)...", timeout_ms=2500)

        self.worker = RecognizeWorker(duration=7.0)
        self.worker.result_ready.connect(self.on_result)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self._on_worker_stopped)
        self.worker.start()

    def _on_worker_stopped(self):
        """Wywoływane dopiero gdy wątek OS faktycznie zakończył działanie — bezpieczne sprzątanie."""
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None
        self._is_listening = False

    def on_result(self, song: TrackResult | None, cover_bytes: bytes):
        self.listen_btn.setEnabled(True)
        self.listen_btn.setText("Słuchaj (Alt + S)")
        self.tray.setIcon(self.icon_idle)
        self.tray.setToolTip("Szazam — wciśnij Lewy Alt + S")

        if not song:
            self.status_label.setText("Nie rozpoznano utworu — spróbuj ponownie.")
            self._notify("Szazam", "Nie rozpoznano utworu :(", timeout_ms=3500)
            return

        self.current_song = song
        self.title_label.setText(song.title)
        self.artist_label.setText(song.artist)
        self.status_label.setText("Rozpoznano!")
        self.yt_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        self.copy_btn.setText("Kopiuj")
        self.tray_yt_action.setEnabled(True)

        cover_path = None
        if cover_bytes:
            pixmap = QPixmap()
            pixmap.loadFromData(cover_bytes)
            scaled = pixmap.scaled(
                150,
                150,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.cover_label.setPixmap(scaled)
            try:
                COVER_TMP_PATH.write_bytes(cover_bytes)
                cover_path = COVER_TMP_PATH
            except Exception:
                pass

        items = add_to_history(song)
        self._refresh_history(items)

        self._notify(
            song.title,
            song.artist,
            icon_path=cover_path,
            timeout_ms=6000,
            with_yt_button=True,
        )

        if self.auto_open_cb.isChecked():
            self.open_yt_music()

    def on_failed(self, error_msg: str):
        self.listen_btn.setEnabled(True)
        self.listen_btn.setText("Słuchaj (Alt + S)")
        self.tray.setIcon(self.icon_idle)
        self.tray.setToolTip("Szazam — wciśnij Lewy Alt + S")
        self.status_label.setText(f"Błąd: {error_msg}")
        self._notify("Szazam — błąd", error_msg, timeout_ms=4000)

    def open_yt_music(self):
        if self.current_song:
            QDesktopServices.openUrl(QUrl(self.current_song.yt_music_url))

    def copy_track(self):
        if self.current_song:
            text = f"{self.current_song.artist} - {self.current_song.title}"
            QApplication.clipboard().setText(text)
            self.copy_btn.setText("Skopiowano!")


    def cleanup(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.wait(2000)
        self.hotkey.stop()
        self.hotkey.wait(1000)
        self.tray.hide()

    def quit_app(self):
        self._quitting = True
        self.cleanup()
        QApplication.quit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    window = SzazamWindow()
    app.aboutToQuit.connect(window.cleanup)

    # Pozwala czysto zamknąć aplikację przez Ctrl+C w terminalu
    signal.signal(signal.SIGINT, lambda *_: window.quit_app())
    keepalive = QTimer()
    keepalive.start(250)
    keepalive.timeout.connect(lambda: None)

    if "--minimized" not in sys.argv:
        window.show()
    sys.exit(app.exec())
