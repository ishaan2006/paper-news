"""Bounded cache for public refresh inputs, outside the Pages directory."""
import gzip
import hashlib
import logging
import os
from pathlib import Path
import time
import zlib

LIMIT = 64 << 20


def read(key, ttl, limit, load, parse):
    directory = os.getenv("PN_CACHE_DIR")
    if not directory:
        return parse(load())
    path = Path(directory) / (hashlib.sha256(key.encode()).hexdigest() + ".gz")
    try:
        if 0 <= time.time() - path.stat().st_mtime < ttl:
            with gzip.open(path) as f:
                raw = f.read(limit + 1)
            if len(raw) <= limit:
                return parse(raw)
    except (OSError, EOFError, ValueError, zlib.error):
        pass
    raw = load()
    value = parse(raw)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(raw, compresslevel=1))
        tmp.replace(path)
    except OSError as exc:
        logging.warning("Skipping cache write: %s", exc)
    return value


def prune(directory):
    size = 0
    for path in sorted(Path(directory).glob("*.gz"), key=lambda p: p.stat().st_mtime, reverse=True):
        size += path.stat().st_size
        if size > LIMIT:
            path.unlink()


if __name__ == "__main__":
    prune(os.environ["PN_CACHE_DIR"])
