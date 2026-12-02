"""The one door to outside sites (EDHREC and Commander Spellbook).

Every request goes through `get_json()`, which:
- keeps answers on disk under $MTG_DATA_DIR/cache for a long time,
- waits between requests to the same site so we stay polite,
- gives up fast and remembers for a while when a site is down, so the deck
  page never hangs on it,
- falls back to an old cached answer when a fresh one can't be had.

When a site can't be reached the callers get None and the deck page shows
less detail. Set MTG_OFFLINE=1 to never touch the network (the tests do).
"""

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import config

DAY = 24 * 3600


@dataclass(frozen=True)
class Site:
    name: str
    max_age: float  # seconds a cached answer stays fresh
    gap: float  # seconds between two requests to this site
    timeout: float = 8.0


SITES = {
    "edhrec": Site("edhrec", 7 * DAY, 1.0),
    "spellbook": Site("spellbook", 14 * DAY, 1.0),
}

DOWN_FOR = 10 * 60  # after a failure, skip the site for this long
MISSING_FOR = 3 * DAY  # remember "not found" answers this long

_lock = threading.Lock()
_last_request: dict[str, float] = {}
_down_until: dict[str, float] = {}
_site_locks = {name: threading.Lock() for name in SITES}

# Swappable in tests.
urlopen = urllib.request.urlopen


def offline() -> bool:
    return os.environ.get("MTG_OFFLINE", "").lower() in ("1", "true", "yes")


def cache_dir() -> Path:
    return config.data_dir() / "cache"


def _path(site: str, url: str, body) -> Path:
    raw = url + "\n" + (json.dumps(body, sort_keys=True) if body is not None else "")
    key = hashlib.sha256(raw.encode()).hexdigest()
    return cache_dir() / site / key[:2] / f"{key}.json"


def _read(path: Path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _write(path: Path, record: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        tmp.replace(path)
    except OSError:
        pass  # a cache we can't write is only slower, never wrong


def is_down(site: str) -> bool:
    return offline() or _down_until.get(site, 0) > time.time()


def get_json(site: str, url: str, body=None):
    """GET (or POST with a JSON body) and return the parsed JSON, or None.

    None means the site said "not found", or could not be reached and nothing
    was cached.
    """
    spec = SITES[site]
    path = _path(site, url, body)
    cached = _read(path)
    now = time.time()
    if cached is not None:
        age = now - cached.get("at", 0)
        fresh_for = MISSING_FOR if cached.get("missing") else spec.max_age
        if age < fresh_for:
            return cached.get("data")
    if is_down(site):
        return cached.get("data") if cached else None

    with _site_locks[site]:
        wait = _last_request.get(site, 0) + spec.gap - time.time()
        if wait > 0:
            time.sleep(wait)
        data = None
        try:
            headers = {"User-Agent": config.USER_AGENT, "Accept": "application/json"}
            payload = None
            if body is not None:
                payload = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST" if payload else "GET")
            with urlopen(req, timeout=spec.timeout) as resp:
                data = json.load(resp)
        except urllib.error.HTTPError as err:
            if err.code == 404:
                _write(path, {"at": time.time(), "url": url, "missing": True, "data": None})
                return None
            return _failed(site, cached)
        except (OSError, ValueError):
            return _failed(site, cached)
        finally:
            _last_request[site] = time.time()
    _write(path, {"at": time.time(), "url": url, "data": data})
    return data


def _failed(site: str, cached):
    with _lock:
        _down_until[site] = time.time() + DOWN_FOR
    return cached.get("data") if cached else None


def reset() -> None:
    """Forget which sites were down (for tests)."""
    _down_until.clear()
    _last_request.clear()
