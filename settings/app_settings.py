import json
from pathlib import Path
from dataclasses import dataclass, asdict

SETTINGS_FILE = Path.home() / ".voiceflow" / "settings.json"

MODEL_SIZES = ["tiny", "base", "small", "medium", "large", "large-turbo"]
LANGUAGES = ["auto", "de", "en"]
ENHANCEMENT_LEVELS = ["none", "minimal", "soft", "medium", "high"]
ENHANCEMENT_STYLES = ["standard", "developer"]
TEXT_OUTPUT_MODES = ["typing", "paste"]
LLM_RUNTIMES = ["ollama", "mlx"]


@dataclass
class AppSettings:
    model_size: str = "large-turbo"
    language: str = "auto"  # "auto" | "de" | "en"
    hotkey: str = "<ctrl>+<shift>+<space>"
    sound_enabled: bool = True
    auto_capitalize: bool = True
    microphone: str = ""  # "" = System-Standard
    transcription_profile: str = "balanced"  # "fast" | "balanced" | "accurate"
    spoken_punctuation_enabled: bool = True
    debug_trace_enabled: bool = False
    enhancement_level: str = "minimal"  # "none" | "minimal" | "soft" | "medium" | "high"
    enhancement_style: str = "standard"  # "standard" | "developer"
    text_output_mode: str = "typing"  # "typing" | "paste"
    llm_runtime: str = "ollama"  # "ollama" | "mlx"
    mlx_model_size: str = "1.5b"  # "1.5b" | "3b" | "phi-4-mini"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""  # z.B. "gemma4:e4b" — leer = noch nicht konfiguriert

    # ------------------------------------------------------------------ persist
    def save(self) -> None:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(SETTINGS_FILE, "w") as f:
            json.dump(asdict(self), f, indent=2)

    @classmethod
    def load(cls) -> "AppSettings":
        if not SETTINGS_FILE.exists():
            return cls()
        try:
            with open(SETTINGS_FILE) as f:
                data = json.load(f)
            valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            return cls(**valid)
        except Exception:
            return cls()
