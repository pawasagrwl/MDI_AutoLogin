# config.py
import json
import logging
import os
import sys
import tempfile
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from startup import (
    current_executable,
    enable_startup,
    disable_startup,
    startup_status,
)

import keyring
import platform

# Explicitly set keyring backend for Windows to ensure it works in PyInstaller bundles
if platform.system() == "Windows":
    try:
        from keyring.backends.Windows import WinVaultKeyring
        keyring.set_keyring(WinVaultKeyring())
    except ImportError:
        # Backend not available, will use default
        pass
    except Exception:
        # Other error, will use default
        pass

APP_NAME = "MDI AutoLogin"
APP_VERSION = "0.2.5"  # Update this when releasing new versions
DEVELOPER_NAME = "Pawas Aggarwal"  # Update with your name/username
SERVICE_NAME = "MDI_AutoLogin"
DEFAULT_SSID = "MDI"

def app_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / SERVICE_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p

def get_config_path() -> Path:
    return app_dir() / "config.json"

def get_log_path() -> Path:
    return app_dir() / "mdi_autologin.log"

def __getattr__(name: str):
    if name == "CONFIG_PATH":
        return get_config_path()
    if name == "LOG_PATH":
        return get_log_path()
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")

DEFAULT_LOGIN_URL = "https://172.16.16.16/24online/servlet/E24onlineHTTPClient"

# Portal error classifiers. They are matched against the *visible* text of the
# portal response (see net._message_text), not raw HTML, and always come from code:
# older versions saved very broad patterns into config.json (a bare "expired" match)
# that misreported temporary portal hiccups as "Account Expired".
DEFAULT_LOGIN_ERROR_PATTERNS = {
    "quota_exceeded": r"\b(quota|data\s*quota|usage\s*quota)\b(?:(?!\bnot\b|\bremaining\b).){0,80}\b(exceed(?:ed)?|exhaust(?:ed)?|over(?:\s*limit)?)\b",
    "too_many_devices": r"\b(max(?:imum)?|too\s*many|simultaneous)\b.{0,40}\b(login|device|session)s?\b",
    "bad_credentials": r"\b(invalid|incorrect|wrong)\b.{0,40}\b(user\s*name|username|user\s*id|credentials?|password)\b|authentication\s*failed",
    "account_expired": r"\b(account|user\s*id|subscription|plan|package|validity)\b.{0,40}\b(expired|inactive|blocked|suspended|disabled)\b|\b(expired|inactive|blocked|suspended|disabled)\s+(account|user\s*id)\b",
    "already_logged_in": r"(already\s*logged\s*in|session\s*exists)",
    "idle_timeout": r"(idle\s*time(?:out)?|session\s*timed\s*out)",
}


def _read_config_file(cfg_path: Path, attempts: int = 3):
    """Read config.json. Retries briefly so a read that races a write (or an
    editor saving the file) does not silently fall back to empty defaults."""
    for i in range(attempts):
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            pass
        if i < attempts - 1:
            time.sleep(0.05)
    logging.getLogger("mdi.config").warning("config.json is unreadable; using defaults.")
    return None


def load_config():
    """Saved settings layered over defaults, so a missing key never raises KeyError."""
    cfg = default_config()
    saved = _read_config_file(get_config_path())
    if not saved:
        return cfg
    for key, val in saved.items():
        if key == "login_error_patterns":
            continue  # always from code, see DEFAULT_LOGIN_ERROR_PATTERNS
        if key == "retry" and isinstance(val, dict):
            cfg["retry"].update(val)
        else:
            cfg[key] = val
    if not cfg.get("accounts") and cfg.get("username"):
        cfg["accounts"] = [{"name": "Main", "username": cfg["username"]}]  # from the one-account days
    return cfg


def default_config() -> dict:
    return {
        "ssid": DEFAULT_SSID,
        "username": "",  # the active account (the one auto-login uses)
        "accounts": [],  # [{"name", "username"}], display order; passwords in keyring
        "login_url": DEFAULT_LOGIN_URL,
        "base_interval": 3,
        "retry_wait": 3,
        "post_timeout": 8,
        "post_grace_s": 2,
        "post_probe_delay_s": 0.3,
        "settle_max": 10,
        "settle_step": 0.5,
        "first_run": True,
        "auto_start_on_launch": True,
        "minimize_on_start": True,
        "dark_mode": False,
        "retry": {
            "max_consecutive": 3,
            "backoff_initial_s": 2,
            "backoff_max_s": 10,
            "cooldown_on_fatal_s": 10,
        },
        "login_error_patterns": dict(DEFAULT_LOGIN_ERROR_PATTERNS),
    }


def save_config(cfg):
    """Atomically replace config.json so a concurrent reader never sees a half-written
    file (which used to make the worker reload empty defaults and lose the username)."""
    atomic_write_text(get_config_path(), json.dumps(cfg, indent=2))


def atomic_write_text(path: Path, data: str):
    """Write via a temp file + os.replace, so readers see the old or the new file, never half."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        for i in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                # Windows refuses the replace while another thread has the file open.
                if i == 19:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass

def get_password(username: str) -> str:
    if not username:
        return ""
    try:
        return keyring.get_password(SERVICE_NAME, username) or ""
    except Exception as e:
        log = logging.getLogger("mdi.config")
        log.error("Failed to get password from keyring: %s", e)
        return ""

def set_password(username: str, password: str):
    if not username:
        return
    try:
        keyring.set_password(SERVICE_NAME, username, password)
    except Exception as e:
        log = logging.getLogger("mdi.config")
        log.error("Failed to set password in keyring: %s", e)
        raise

def is_autostart_enabled() -> bool:
    return startup_status()

def set_autostart(enable: bool, exe_path: str = "") -> bool:
    exe = exe_path or current_executable()
    if enable:
        return enable_startup(exe)
    return disable_startup()

def setup_logger():
    lg = logging.getLogger("mdi")
    lg.setLevel(logging.INFO)
    log_p = get_log_path()
    if not any(isinstance(h, RotatingFileHandler) for h in lg.handlers):
        fh = RotatingFileHandler(log_p, maxBytes=512 * 1024, backupCount=3, encoding="utf-8", delay=True)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(fh)
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in lg.handlers):
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(sh)
    lg.info("Log file: %s", log_p)
    return lg