"""Durable local storage adapter for uploaded PDF originals."""

import hashlib
import os
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from documents.service import UploadTooLarge


class LocalFileStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    def put_stream(self, content: BinaryIO, max_bytes: int) -> tuple[str, str]:
        self._root.mkdir(parents=True, exist_ok=True)
        storage_key = uuid4().hex
        temporary_path = self._root / f".{storage_key}.part"
        final_path = self._root / storage_key
        digest = hashlib.sha256()
        total = 0
        try:
            with temporary_path.open("xb") as output:
                while chunk := content.read(64 * 1024):
                    total += len(chunk)
                    if total > max_bytes:
                        raise UploadTooLarge("uploaded PDF exceeds the byte limit")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, final_path)
        except Exception:
            temporary_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            raise
        return storage_key, digest.hexdigest()

    def delete(self, storage_key: str) -> None:
        self._path_for(storage_key).unlink(missing_ok=True)

    def read_bytes(self, storage_key: str) -> bytes:
        """Read a stored original by its opaque, server-generated key."""
        return self._path_for(storage_key).read_bytes()

    def _path_for(self, storage_key: str) -> Path:
        if not storage_key or Path(storage_key).name != storage_key:
            raise ValueError("Invalid storage key")
        return self._root / storage_key
