import select
import time

from PyQt6.QtCore import QThread, pyqtSignal
from Xlib import X, XK, display


class GlobalHotkey(QThread):
    """Nasłuchuje globalnego skrótu (domyślnie Lewy Alt + S) w X11."""

    triggered = pyqtSignal()

    def __init__(self, key: str = "s", modifier: int = X.Mod1Mask):
        super().__init__()
        self.key = key
        self.modifier = modifier
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        disp = display.Display()
        root = disp.screen().root

        keysym = XK.string_to_keysym(self.key)
        keycode = disp.keysym_to_keycode(keysym)

        # W X11 CapsLock (LockMask) i NumLock (Mod2Mask) są traktowane jak modyfikatory.
        # Rejestrujemy wszystkie 4 kombinacje, żeby skrót działał niezależnie od NumLock/CapsLock.
        ignored_masks = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)

        for mask in ignored_masks:
            root.grab_key(
                keycode,
                self.modifier | mask,
                True,
                X.GrabModeAsync,
                X.GrabModeAsync,
            )

        root.change_attributes(event_mask=X.KeyPressMask)
        disp.sync()

        last_trigger = 0.0

        try:
            while self._running:
                ready, _, _ = select.select([disp], [], [], 0.2)
                if not ready and disp.pending_events() == 0:
                    continue

                while True:
                    event = disp.next_event()
                    if event.type == X.KeyPress and event.detail == keycode:
                        now = time.monotonic()
                        if now - last_trigger > 0.5:  # anty-spam przy przytrzymaniu klawisza
                            last_trigger = now
                            self.triggered.emit()
                    if disp.pending_events() == 0:
                        break
        finally:
            for mask in ignored_masks:
                root.ungrab_key(keycode, self.modifier | mask)
            disp.flush()
            disp.close()


if __name__ == "__main__":
    import signal
    import sys
    from PyQt6.QtCore import QCoreApplication

    app = QCoreApplication(sys.argv)
    signal.signal(signal.SIGINT, lambda *_: app.quit())

    hk = GlobalHotkey(key="s", modifier=X.Mod1Mask)
    hk.triggered.connect(lambda: print("Wykryto globalny skrót Lewy Alt + S!"))
    hk.start()

    print("Nasłuchuję... Kliknij inne okno i wciśnij Lewy Alt + S (Ctrl+C kończy).")
    try:
        app.exec()
    finally:
        hk.stop()
        hk.wait()
