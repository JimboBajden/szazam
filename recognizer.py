import asyncio
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import quote_plus

from shazamio import Shazam

from audio import record_system_audio

try:
    from ytmusicapi import YTMusic

    _ytm_client: YTMusic | None = YTMusic()
except Exception:
    _ytm_client = None


@dataclass
class TrackResult:
    title: str
    artist: str
    shazam_url: str | None
    yt_music_url: str
    cover_url: str | None


def _normalize(text: str) -> str:
    """Ujednolica tekst do porównywania (małe litery, bez znaków interpunkcyjnych)."""
    cleaned = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(cleaned.split())


def _strip_brackets(text: str) -> str:
    """Usuwa dopiski w nawiasach typu (feat. ...), (Official Video), (long ver.)."""
    return re.sub(r"[\(\[\{].*?[\)\]\}]", " ", text)


def _score_candidate(item: dict, target_artist: str, target_title: str, is_song: bool) -> float:
    """Ocenia, czy wynik z YouTube Music naprawdę pasuje do rozpoznanego utworu (0 = odrzuć)."""
    if not item.get("videoId"):
        return 0.0

    item_title = _normalize(item.get("title", ""))
    item_artists = " ".join(_normalize(a.get("name", "")) for a in item.get("artists", []))
    combined = f"{item_artists} {item_title}"

    base_title = _normalize(_strip_brackets(target_title)) or _normalize(target_title)
    if not base_title or not item_title:
        return 0.0

    # 1. Sprawdzenie tytułu
    title_ratio = SequenceMatcher(None, base_title, item_title).ratio()
    title_words = base_title.split()
    matched_words = sum(1 for w in title_words if w in item_title)
    word_overlap = matched_words / len(title_words) if title_words else 0.0

    title_ok = (base_title in item_title) or (title_ratio >= 0.65) or (word_overlap >= 0.7)
    if not title_ok:
        return 0.0

    # 2. Sprawdzenie wykonawcy (rozbijamy przy kolaboracjach typu "A, B & C")
    artist_parts = [
        _normalize(part)
        for part in re.split(r"[,&/]|feat\.?|ft\.?", target_artist, flags=re.IGNORECASE)
    ]
    artist_parts = [p for p in artist_parts if len(p) >= 2]

    artist_in_artists = any(part in item_artists for part in artist_parts)
    artist_in_combined = any(part in combined for part in artist_parts)
    if not artist_in_combined:
        return 0.0

    # 3. Punktacja — wygrywają dokładne trafienia, z premią dla oficjalnego audio ("songs")
    score = title_ratio + word_overlap
    if base_title in item_title:
        score += 0.5
    if artist_in_artists:
        score += 0.6
    if is_song:
        score += 0.3
    return score


def _build_yt_music_search_url(artist: str, title: str) -> str:
    """Zapasowy link do wyszukiwarki YouTube Music — działa zawsze."""
    query = quote_plus(f"{artist} {title}")
    return f"https://music.youtube.com/search?q={query}"


def _find_yt_music_url(artist: str, title: str) -> str:
    """Szuka zweryfikowanego utworu w YouTube Music (watch?v=), w razie wątpliwości daje search."""
    if _ytm_client is not None:
        query = f"{artist} {title}"
        best_url: str | None = None
        best_score = 0.0

        for result_filter in ("songs", "videos"):
            is_song = result_filter == "songs"
            try:
                results = _ytm_client.search(query, filter=result_filter, limit=5)
            except Exception:
                continue

            for item in results:
                score = _score_candidate(item, artist, title, is_song=is_song)
                if score > best_score:
                    best_score = score
                    best_url = f"https://music.youtube.com/watch?v={item['videoId']}"

            # Jeśli już znaleźliśmy mocne oficjalne audio w "songs", nie musimy szukać dalej
            if is_song and best_score >= 2.0:
                break

        if best_url:
            return best_url

    return _build_yt_music_search_url(artist, title)


async def recognize_audio(audio_bytes: bytes) -> TrackResult | None:
    """Rozpoznaje utwór z bajtów WAV i zwraca TrackResult albo None."""
    async with Shazam() as shazam:
        result = await shazam.recognize(audio_bytes)
        track = result.get("track")
        if not track:
            return None

        title = track.get("title", "Nieznany tytuł")
        artist = track.get("subtitle", "Nieznany wykonawca")
        yt_music_url = await asyncio.to_thread(_find_yt_music_url, artist, title)

        return TrackResult(
            title=title,
            artist=artist,
            shazam_url=track.get("url"),
            yt_music_url=yt_music_url,
            cover_url=track.get("images", {}).get("coverart"),
        )


def listen_and_recognize(duration: float = 7.0) -> TrackResult | None:
    """Wygodna funkcja łącząca nagrywanie z rozpoznawaniem."""
    audio_bytes = record_system_audio(duration=duration)
    return asyncio.run(recognize_audio(audio_bytes))


if __name__ == "__main__":
    print("Słucham przez 7 sekund...")
    song = listen_and_recognize(duration=7.0)
    if not song:
        print("Nie rozpoznano utworu :(")
    else:
        print(f"Znaleziono: {song.artist} — {song.title}")
        print(f"YouTube Music: {song.yt_music_url}")
        if song.shazam_url:
            print(f"Shazam:        {song.shazam_url}")
