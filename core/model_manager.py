"""
Model-Cache Prüfung für mlx-whisper / HuggingFace.

Prüft ob ein Modell bereits lokal gecacht ist, damit die UI
den User warnen kann bevor der erste (langsame) Download startet.
"""

from pathlib import Path

# HuggingFace Cache-Verzeichnis
HF_CACHE = Path.home() / ".cache" / "huggingface" / "hub"


def is_model_cached(repo_id: str) -> bool:
    """
    Prüft ob das Modell vollständig heruntergeladen ist.
    z.B. repo_id = "mlx-community/whisper-small-mlx"

    Wichtig: HuggingFace Hub legt die Verzeichnisstruktur (inkl. leerer
    Snapshot-Unterordner) schon beim Download-Start an — any(iterdir()) würde
    dann True liefern, obwohl noch keine Modelldateien vorhanden sind.
    Daher prüfen wir ob mindestens eine echte Gewichtsdatei (≥1 MB) existiert.
    """
    # "mlx-community/whisper-small-mlx" → "models--mlx-community--whisper-small-mlx"
    folder = "models--" + repo_id.replace("/", "--")
    snapshots = HF_CACHE / folder / "snapshots"
    try:
        if not snapshots.exists():
            return False
        for snap_dir in snapshots.iterdir():
            if not snap_dir.is_dir():
                continue
            for f in snap_dir.rglob("*"):
                # .npz / .safetensors / .bin sind mlx-whisper Gewichtsdateien
                if f.suffix in (".npz", ".safetensors", ".bin"):
                    try:
                        if f.stat().st_size > 1_000_000:  # mind. 1 MB
                            return True
                    except OSError:
                        pass
        return False
    except Exception:
        return False


def model_size_label(repo_id: str) -> str:
    """Gibt eine lesbare Größenangabe für das Modell zurück."""
    sizes = {
        "tiny": "~75 MB",
        "base": "~145 MB",
        "small": "~466 MB",
        "medium": "~1.5 GB",
        "large": "~3.1 GB",
    }
    for key, label in sizes.items():
        if key in repo_id:
            return label
    return ""
