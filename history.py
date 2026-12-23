import json
from datetime import datetime
from pathlib import Path

from recognizer import TrackResult

HISTORY_FILE = Path(__file__).with_name("history.json")
MAX_ITEMS = 15


def load_history() -> list[dict]:
    """Wczytuje listę ostatnio rozpoznanych utworów z history.json."""
    if not HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_history(items: list[dict]) -> None:
    HISTORY_FILE.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def add_to_history(song: TrackResult) -> list[dict]:
    """Dodaje utwór na górę historii (bez duplikowania tego samego pod rząd) i zapisuje plik."""
    items = load_history()
    entry = {
        "title": song.title,
        "artist": song.artist,
        "yt_music_url": song.yt_music_url,
        "shazam_url": song.shazam_url,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    # Jeśli ten sam utwór był już na samej górze, tylko odświeżamy wpis
    if items and items[0].get("title") == song.title and items[0].get("artist") == song.artist:
        items[0] = entry
    else:
        items.insert(0, entry)

    items = items[:MAX_ITEMS]
    _save_history(items)
    return items


def remove_from_history(index: int) -> list[dict]:
    """Usuwa pojedynczy wpis o podanym indeksie i zapisuje plik."""
    items = load_history()
    if 0 <= index < len(items):
        items.pop(index)
        _save_history(items)
    return items


def clear_history() -> list[dict]:
    """Czyści całą historię utworów."""
    _save_history([])
    return []
