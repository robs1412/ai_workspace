"""Lossless size-based rotation for diagnostic JSONL logs."""
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import uuid


def compress_verified(source):
    """Remove an inactive raw segment only after a full archive readback."""
    source = Path(source)
    before = source.stat()
    archive = source.with_suffix(source.suffix + '.gz')
    temporary = archive.with_suffix(archive.suffix + '.tmp')
    digest = hashlib.sha256()
    try:
        with source.open('rb') as reader, gzip.open(temporary, 'wb', compresslevel=6) as writer:
            while block := reader.read(1024 * 1024):
                digest.update(block)
                writer.write(block)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
    verified = hashlib.sha256()
    count = 0
    with gzip.open(temporary, 'rb') as reader:
        while block := reader.read(1024 * 1024):
            count += len(block)
            verified.update(block)
    after = source.stat()
    if (count != before.st_size or digest.digest() != verified.digest()
            or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
        raise RuntimeError('Diagnostic archive verification failed; raw log retained')
    os.replace(temporary, archive)
    source.unlink()
    return archive


def append_health_jsonl(path, row, max_bytes=32 * 1024 * 1024):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # All writers to the live log serialize rotation and append on this lock.
    with path.with_suffix(path.suffix + '.rotation.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists() and path.stat().st_size >= max_bytes:
            archive_dir = path.parent / 'archive' / 'size-rotation'
            archive_dir.mkdir(parents=True, exist_ok=True)
            segment = archive_dir / (path.stem + '-' + uuid.uuid4().hex + '.jsonl')
            path.rename(segment)
            try:
                compress_verified(segment)
            except OSError:
                # Low disk space must not lose the raw segment or stop health reporting.
                pass
        with path.open('a', encoding='utf-8') as writer:
            writer.write(json.dumps(row, sort_keys=True) + '\n')
