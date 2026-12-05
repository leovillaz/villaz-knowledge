"""Explicit opt-in for the unified PRD API; no automatic migration."""
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit


def configured_database(expected=None):
    env = os.environ
    if (env.get("VILLAZ_ENV") != "prd"
            or env.get("VILLAZ_API_V2_PRD") != "1"
            or env.get("VILLAZ_AUTH_ALLOW_HTTP", "0") != "0"
            or env.get("VILLAZ_AUTH_DATABASE")):
        raise RuntimeError("PRD v2 requires explicit HTTPS configuration.")
    origin = env.get("VILLAZ_AUTH_ORIGIN", "")
    try:
        u = urlsplit(origin)
        host = u.hostname or ""
        authority = f"[{host}]" if ":" in host else host
        if u.port is not None:
            authority += f":{u.port}"
        if (u.scheme != "https" or not re.fullmatch(r"[a-z0-9.:-]+", host)
                or u.port in (0, 443) or origin != f"https://{authority}"):
            raise ValueError
    except ValueError:
        raise RuntimeError("Invalid PRD origin.") from None
    raw = env.get("VILLAZ_DATABASE", "")
    try:
        path = Path(raw)
        if (not path.is_absolute() or str(path) != raw
                or env.get("VILLAZ_PRD_DATABASE") != raw
                or path.resolve(strict=True) != path
                or (expected is not None and Path(expected) != path)):
            raise ValueError
        dev = Path(env.get("VILLAZ_DEV_ROOT",
                            "/mnt/DADOS/villaz-knowledge-environments/dev"))
        if not dev.is_absolute() or path.is_relative_to(dev.resolve()):
            raise ValueError
        info, directory = path.stat(), path.parent.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1
                or not stat.S_ISDIR(directory.st_mode)
                or directory.st_uid != os.geteuid() or directory.st_mode & 0o077):
            raise ValueError
    except (OSError, ValueError, RuntimeError):
        raise RuntimeError("PRD database path not authorized.") from None
    return path
