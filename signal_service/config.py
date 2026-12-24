"""Настройки сервиса. Секреты — только из окружения или signal_service/.env, в базу и в ответы API не попадают."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent


def load_env(path: Path = ROOT / ".env") -> None:
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
STATE = Path(os.environ.get("SIGNAL_STATE", ROOT / "state"))
env = os.environ.get

# То, что администратор меняет на ходу через PUT /v1/admin/settings (хранится в базе, действует со следующего звонка)
DEFAULTS = {
    "provider": env("SIGNAL_PROVIDER", "rules"),     # какая модель оценивает: имя из llm.providers() или rules
    "denoise": env("SIGNAL_DENOISE", "auto"),        # off | auto | gtcrn | dpdfnet | dpdfnet2
    "denoise_wet": float(env("SIGNAL_DENOISE_WET", "0.5")),
    "denoise_snr": float(env("SIGNAL_DENOISE_SNR", "20")),  # auto: чистим, если речь громче шума меньше чем на столько дБ
    "ears": env("SIGNAL_EARS", "auto"),               # one | auto | all: сколько моделей слушают запись; auto — четыре прослушивания только на плохом звуке
    "tone": env("SIGNAL_TONE", ""),                   # вторая модель интонации: имя из providers.json с "audio": true; пусто — только GigaAM-Emo
    "keep_audio_days": int(env("SIGNAL_KEEP_AUDIO_DAYS", "7")),
    "crm_poll_minutes": int(env("SIGNAL_CRM_POLL_MINUTES", "15")),
    "webhook_events": ["call.completed", "call.failed", "review.saved"],
}
