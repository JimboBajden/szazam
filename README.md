# Szazam

A lightweight, system-wide Linux desktop music recognizer — like Shazam, but for **everything playing on your computer** (browsers like Firefox/Chrome on X/Twitter or YouTube, Discord, games, media players, etc.).

Press **`Left Alt + S`** from any window, wait 7 seconds, and get the song title, artist, album art, and a direct link to **YouTube Music** — completely free, with **no API keys** required.

---

## Features

- **System-wide loopback audio capture:** Records directly from your active Linux audio output (`@DEFAULT_MONITOR@`) in memory (RAM) without creating temporary audio files or requiring virtual cables.
- **Global hotkey (`Left Alt + S`):** Trigger recognition from anywhere — even inside fullscreen games or while scrolling Twitter/X — without breaking `Right Alt (AltGr) + S` for accented characters (such as `ś`).
- **Smart YouTube Music linking:** Uses `ytmusicapi` with title/artist candidate verification to link straight to the exact YouTube Music track (`music.youtube.com/watch?v=...`), preferring official audio tracks over music videos and falling back safely to search if uncertain.
- **System tray & clickable notifications:** Closing the window minimizes it to the system tray (icon turns red while listening). Native notifications display album cover art and let you click to open the app or jump straight into YouTube Music.
- **Auto-open option & clipboard copy:** Optional checkbox to automatically open recognized tracks in YouTube Music, plus one-click `Artist - Title` copy.
- **Local history:** Saves up to 50 recent tracks in `history.json`. Left-click an item to open in YouTube Music, right-click to copy or delete, or clear the entire list.

---

## How It Works

```text
[System Audio Output]
        │  parec --device=@DEFAULT_MONITOR@ (7s raw PCM -> in-memory WAV)
        ▼
    audio.py
        │  WAV bytes (RAM)
        ▼
  recognizer.py ──► shazamio (local Rust audio fingerprint -> Shazam match)
        │       └──► ytmusicapi (verified match -> music.youtube.com/watch?v=...)
        ▼
     app.py ──► PyQt6 UI + System Tray + notify-send + history.json
        ▲
   hotkey.py ──► X11 XGrabKey (Left Alt + S, NumLock/CapsLock safe)
```

1. **Audio capture ([audio.py](audio.py)):** Spawns `parec` against `@DEFAULT_MONITOR@` in raw 16-bit 44.1 kHz stereo PCM mode and reads the exact byte count for the target duration (`44100 * 2 * 2 * duration`), using `select.select()` so silence/suspended sinks time out cleanly instead of hanging. Wraps the PCM frames into a WAV container in RAM via `io.BytesIO` and `wave`.
2. **Song recognition ([recognizer.py](recognizer.py)):** Passes the in-memory WAV bytes to `shazamio` (`shazamio-core` computes the acoustic fingerprint locally in Rust and queries Shazam). Once a track is identified, `ytmusicapi` searches YouTube Music (`songs` first, then `videos`) and scores the top candidates against both artist and title so unrelated fuzzy matches are rejected.
3. **Global hotkey ([hotkey.py](hotkey.py)):** Uses `python-xlib` (`XGrabKey`) in a background `QThread` to listen exclusively for `Left Alt + S` (covering all 4 CapsLock/NumLock modifier masks) without hooking every keystroke.
4. **Desktop UI ([app.py](app.py) & [history.py](history.py)):** Built with PyQt6. Recognition and cover art download run in a background `QThread` so the UI never freezes. Desktop notifications are sent via `notify-send` with clickable action support (`-A`).

---

## Requirements & Compatibility

- **OS:** Linux (tested on Linux Mint / Cinnamon X11)
- **Audio server:** **PipeWire** (with `pipewire-pulse`) or **PulseAudio** (`parec` installed)
- **Display server:** **X11** for the built-in global hotkey (`hotkey.py`). *(On Wayland, the app UI and audio capture still work, and you can bind a system shortcut instead.)*
- **Python:** 3.10+ (tested on Python 3.12)
- **System packages (Debian / Ubuntu / Linux Mint):**
  ```bash
  sudo apt update && sudo apt install -y python3-venv libxcb-cursor0 pulseaudio-utils libnotify-bin
  ```

---

## Installation

```bash
git clone <your-repo-url> szazam
cd szazam

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## Usage

Run the application:
```bash
source .venv/bin/activate
python app.py
```

Start minimized directly to the system tray (useful for autostart):
```bash
python app.py --minimized
```

### Controls
- **`Left Alt + S`** (global) or **Słuchaj** button — listen for 7 seconds and identify the playing track.
- **Close window (`X`)** — hides the app to the system tray so the hotkey keeps working in the background.
- **Right-click tray icon → `Zakończ`** — completely exits the app.
- **Click notification** — brings the Szazam window to the front (or click **YouTube Music** directly on the notification).
- **History list** — left-click to open in YouTube Music; right-click to open, copy, or remove an entry.

### Optional: Linux Application Menu & Autostart

Edit the paths inside `szazam.desktop` to match where you cloned the project, then install it:

```bash
# Add to application menu
mkdir -p ~/.local/share/applications
cp szazam.desktop ~/.local/share/applications/

# Optional: autostart minimized to tray on login
mkdir -p ~/.config/autostart
sed 's|app.py|app.py --minimized|' szazam.desktop > ~/.config/autostart/szazam.desktop
```

---

## Project Structure

```text
szazam/
├── app.py            # PyQt6 GUI, system tray, clickable notifications
├── audio.py          # PipeWire/PulseAudio loopback capture into RAM WAV
├── recognizer.py     # Shazam recognition + verified YouTube Music lookup
├── hotkey.py         # X11 global hotkey listener (Left Alt + S)
├── history.py        # JSON persistence for recognized tracks
├── icon.svg          # App launcher icon
├── szazam.desktop    # Desktop entry template for Linux app menu / autostart
├── requirements.txt  # Python dependencies
└── README.md
```

---

## Notes & Privacy

- Captured audio is kept strictly in memory (RAM) for the duration of recognition and is never written to disk.
- Only the acoustic fingerprint (generated locally by `shazamio-core`) is sent to Shazam, and only the recognized `artist + title` text is queried on YouTube Music.
- If you want to change the global hotkey, adjust `GlobalHotkey(key="s")` in `app.py` / `hotkey.py`.
