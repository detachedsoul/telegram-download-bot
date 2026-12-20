from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    bot_token: str
    data: Path
    max_batch_bytes: int
    max_file_bytes: int
    max_files: int
    max_scan_messages: int
    keep_hours: int
    lan_host: str = "0.0.0.0"
    lan_port: int = 8765
    lan_base_url: str = ""
    lan_link_minutes: int = 0
    lan_max_zip_bytes: int = 3900 * 1024**2
    local_download_dir: Path | None = None

    @classmethod
    def load(cls, require_bot=True):
        load_dotenv()
        try:
            api_id = int(os.environ["TELEGRAM_API_ID"])
            api_hash = os.environ["TELEGRAM_API_HASH"].strip()
            bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
            if not api_hash or (require_bot and not bot_token):
                raise ValueError()
        except (KeyError, ValueError):
            raise SystemExit("Fill TELEGRAM_API_ID, TELEGRAM_API_HASH, and TELEGRAM_BOT_TOKEN in .env first.")
        data = Path(os.getenv("DATA_DIR", "./data")).resolve()
        data.mkdir(parents=True, exist_ok=True, mode=0o700)
        config = cls(api_id, api_hash, bot_token, data,
                   int(os.getenv("MAX_BATCH_MB", "10240")) * 1024**2,
                   int(os.getenv("MAX_FILE_MB", "1900")) * 1024**2,
                   int(os.getenv("MAX_FILES", "5000")),
                   int(os.getenv("MAX_SCAN_MESSAGES", "100000")),
                   int(os.getenv("KEEP_HOURS", "24")),
                   os.getenv("LAN_HOST", "0.0.0.0"), int(os.getenv("LAN_PORT", "8765")),
                   os.getenv("LAN_BASE_URL", "").strip(), int(os.getenv("LAN_LINK_MINUTES", "0")),
                   int(os.getenv("LAN_MAX_ZIP_MB", "3900")) * 1024**2,
                   Path(os.getenv("LOCAL_DOWNLOAD_DIR", "./downloads").strip() or "./downloads").expanduser().resolve())
        if min(config.max_batch_bytes, config.max_file_bytes, config.max_files, config.max_scan_messages, config.keep_hours) <= 0:
            raise SystemExit("All safety limits and KEEP_HOURS must be positive integers.")
        if not 1 <= config.lan_port <= 65535 or (config.lan_link_minutes < 0 or config.lan_max_zip_bytes <= 0):
            raise SystemExit("LAN_PORT must be 1–65535; LAN_LINK_MINUTES must be >=0 (0=never), ZIP cap positive.")
        return config
