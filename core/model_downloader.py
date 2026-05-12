"""
Modell-Download mit Fortschritts-Tracking.

Strategie:
  1. model_info() → Gesamtgröße aller Dateien
  2. snapshot_download() in Hintergrund-Thread
  3. Alle 500ms Cache-Verzeichnis messen → Fortschritt / ETA berechnen
  4. Fortschritt via Callback melden
"""

import threading
import time
from pathlib import Path


HF_CACHE = Path.home() / ".cache" / "huggingface" / "hub"


def _cache_dir_for_repo(repo_id: str) -> Path:
    name = "models--" + repo_id.replace("/", "--")
    return HF_CACHE / name


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _get_total_size(repo_id: str) -> int:
    """Gesamtgröße aller Modelldateien in Bytes."""
    try:
        from huggingface_hub import model_info

        info = model_info(repo_id)
        return sum(s.size or 0 for s in info.siblings)
    except Exception:
        return 0


def download_model(
    repo_id: str,
    on_progress,  # (downloaded_bytes, total_bytes, eta_seconds)
    on_done,  # ()
    on_error,  # (exception)
) -> None:
    """Startet Download in Hintergrund-Thread."""
    threading.Thread(
        target=_download_worker,
        args=(repo_id, on_progress, on_done, on_error),
        daemon=True,
    ).start()


def _download_worker(repo_id, on_progress, on_done, on_error):
    try:
        total = _get_total_size(repo_id)
        cache_dir = _cache_dir_for_repo(repo_id)

        # Download starten
        done_event = threading.Event()
        error_box = [None]

        def _do():
            try:
                from huggingface_hub import snapshot_download

                snapshot_download(repo_id=repo_id)
            except Exception as exc:
                error_box[0] = exc
            finally:
                done_event.set()

        threading.Thread(target=_do, daemon=True).start()

        # Fortschritt überwachen
        start_time = time.time()
        last_bytes = 0
        last_time = start_time

        while not done_event.is_set():
            current = _dir_size(cache_dir)
            now = time.time()
            delta_t = now - last_time
            delta_b = current - last_bytes

            if delta_t > 0 and delta_b >= 0:
                speed = delta_b / delta_t  # bytes/s
                remaining = max(0, total - current)
                eta = (remaining / speed) if speed > 10 else 0
            else:
                eta = 0

            last_bytes = current
            last_time = now

            try:
                on_progress(current, total, eta)
            except Exception:
                pass

            done_event.wait(0.5)

        if error_box[0]:
            on_error(error_box[0])
        else:
            on_done()

    except Exception as exc:
        on_error(exc)
