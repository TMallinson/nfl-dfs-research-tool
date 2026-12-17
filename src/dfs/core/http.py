"""Cached, polite HTTP fetcher for the raw layer.

fetch(url, dest) writes the body once to `dest` with a `<dest>.meta.json` sidecar (url, fetched_at, status,
bytes, sha256) and never refetches an existing file. Generic User-Agent, a minimum delay between requests,
and no credentials or personal data are ever sent.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import httpx

from dfs.core.paths import utcnow_iso

USER_AGENT = "dfs-research-script/0.1 (personal research; cached)"
MIN_DELAY_S = 1.0
_last = 0.0


def fetch(url: str, dest: Path, timeout: float = 60.0) -> Path:
    global _last
    dest = Path(dest)
    if dest.exists():
        return dest
    wait = MIN_DELAY_S - (time.monotonic() - _last)
    if wait > 0:
        time.sleep(wait)
    _last = time.monotonic()
    r = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True)
    r.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(r.content)
    tmp.rename(dest)
    meta = {
        "url": url,
        "fetched_at": utcnow_iso(),
        "status": r.status_code,
        "bytes": len(r.content),
        "sha256": hashlib.sha256(r.content).hexdigest(),
    }
    Path(str(dest) + ".meta.json").write_text(json.dumps(meta, indent=2))
    return dest


def fetch_json(url: str, dest: Path) -> dict | list:
    return json.loads(fetch(url, dest).read_text())
