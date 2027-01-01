"""Settings. Environment variables override <home>/config.json, which overrides the defaults."""
import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

LANGS = ("ja", "en")


def default_home() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or (os.environ.get("LOCALAPPDATA") if os.name == "nt" else None)
    return (Path(base) if base else Path.home() / ".local/share") / "damedashi"


@dataclass(frozen=True)
class Config:
    home: Path
    port: int = 4331
    public_url: str = ""      # e.g. https://review.example.ts.net:8447 when a reverse proxy of your own forwards to 127.0.0.1
    rules_dir: Path | None = None
    lang: str = "ja"

    @property
    def rules(self) -> Path:
        return self.rules_dir or self.home / "rules"

    @property
    def local_origins(self) -> set[str]:
        return {f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"}

    @property
    def public_origin(self) -> str:
        if not self.public_url:
            return ""
        u = urlsplit(self.public_url)
        return f"{u.scheme}://{u.netloc}".lower()

    @property
    def origins(self) -> set[str]:
        """Exact scheme://host:port values accepted in the Origin header."""
        return self.local_origins | ({self.public_origin} if self.public_origin else set())

    @property
    def hosts(self) -> set[str]:
        """Exact values accepted in the Host header (host:port, lower case)."""
        out = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        if self.public_url:
            u = urlsplit(self.public_url)
            out.add(u.netloc.lower())
            if u.port is None:          # browsers omit the default port in Host
                out.add(f"{u.hostname}:{443 if u.scheme == 'https' else 80}".lower())
        return out

    @property
    def secure_cookie(self) -> bool:
        return self.public_url.lower().startswith("https://")

    @property
    def base_url(self) -> str:
        return self.public_url.rstrip("/") if self.public_url else f"http://127.0.0.1:{self.port}"


def normalize_origin(url: str) -> str:
    """public_url must be an origin: scheme://host[:port] with nothing else. The default port is dropped."""
    if not url:
        return ""
    u = urlsplit(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ("", "/"):
        raise ValueError("public_url must look like https://host[:port] (no path, query or user name)")
    default = 443 if u.scheme == "https" else 80
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    return f"{u.scheme}://{host}" + (f":{u.port}" if u.port and u.port != default else "")


def load(env=None) -> Config:
    env = os.environ if env is None else env
    # absolute, because the server and later commands may run in another folder
    home = Path(env.get("DAMEDASHI_HOME") or default_home()).expanduser().absolute()
    try:
        raw = json.loads((home / "config.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    pick = lambda key, name, default: env.get(name) or raw.get(key) or default
    public = normalize_origin(str(pick("public_url", "DAMEDASHI_PUBLIC_URL", "")))
    lang = str(pick("lang", "DAMEDASHI_LANG", "ja")).lower()
    rules = pick("rules_dir", "DAMEDASHI_RULES_DIR", "")
    return Config(home=home, port=int(pick("port", "DAMEDASHI_PORT", 4331)), public_url=public,
                  rules_dir=Path(rules).expanduser().absolute() if rules else None, lang=lang if lang in LANGS else "ja")


_current: Config | None = None


def current() -> Config:
    global _current
    if _current is None:
        _current = load()
    return _current


def reset() -> None:
    """Forget the cached settings (tests change the environment)."""
    global _current
    _current = None
