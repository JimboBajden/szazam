import io
import select
import subprocess
import time
import wave

SAMPLE_RATE = 44100
CHANNELS = 2
SAMPLE_WIDTH = 2  # 16-bit (s16le) = 2 bajty na próbkę


def record_system_audio(duration: float = 6.0, device: str = "@DEFAULT_MONITOR@") -> bytes:
    """Nagrywa dokładnie `duration` sekund z wyjścia systemowego i zwraca plik WAV jako bytes."""
    bytes_per_second = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH
    target_bytes = int(bytes_per_second * duration)

    cmd = [
        "parec",
        f"--device={device}",
        "--raw",
        "--format=s16le",
        f"--rate={SAMPLE_RATE}",
        f"--channels={CHANNELS}",
        "--latency-msec=100",
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    chunks: list[bytes] = []
    collected = 0
    deadline = time.monotonic() + duration + 3.0  # zapas czasu, gdyby w systemie była cisza

    try:
        while collected < target_bytes:
            remaining_time = deadline - time.monotonic()
            if remaining_time <= 0:
                break

            # Czekamy max 0.5s na kolejną porcję bajtów, żeby nie zawiesić programu przy ciszy
            ready, _, _ = select.select([proc.stdout], [], [], min(0.5, remaining_time))
            if not ready:
                continue

            chunk = proc.stdout.read(min(4096, target_bytes - collected))
            if not chunk:
                break

            chunks.append(chunk)
            collected += len(chunk)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            proc.kill()

    if collected < bytes_per_second:
        raise RuntimeError("Nie wykryto dźwięku na wyjściu systemowym (czy coś właśnie gra?).")

    # Pakujemy surowe bajty PCM w poprawny plik WAV w pamięci RAM (bez zapisywania na dysk)
    wav_buffer = io.BytesIO()
    with wave.open(wav_buffer, "wb") as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(SAMPLE_RATE)
        wav_file.writeframes(b"".join(chunks))

    return wav_buffer.getvalue()