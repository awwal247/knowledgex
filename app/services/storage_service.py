# knowledgex/app/services/storage_service.py
"""Private object storage.

Production uses a private Supabase Storage bucket through the service-role key,
which stays on the server. Local development uses a directory under instance/.
Object paths always start with the owner's public id so they are scoped per user.
Signed URLs are only created after the caller has authorised access.
"""
from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path
from urllib.parse import quote

import requests

log = logging.getLogger(__name__)


class StorageError(RuntimeError):
    pass


def build_object_path(owner_public_id: str, document_public_id: str, kind: str, filename: str) -> str:
    """kind is 'original' or 'v<number>'. Filename is reduced to a safe tail."""
    tail = Path(filename).name or "file"
    return f"{owner_public_id}/{document_public_id}/{kind}/{uuid.uuid4().hex[:8]}_{tail}"


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, path: str) -> Path:
        target = (self.root / path).resolve()
        if self.root not in target.parents:
            raise StorageError("Invalid storage path")
        return target

    def upload(self, path: str, data: bytes, content_type: str) -> None:
        target = self._resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def download(self, path: str) -> bytes:
        target = self._resolve(path)
        if not target.is_file():
            raise StorageError("Object not found")
        return target.read_bytes()

    def delete(self, path: str) -> None:
        target = self._resolve(path)
        if target.is_file():
            target.unlink()

    def delete_prefix(self, prefix: str) -> None:
        target = self._resolve(prefix)
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)

    def signed_url(self, path: str, expires_in: int = 300) -> str | None:
        # Local files are served through an authorised Flask route instead.
        return None


class SupabaseStorage:
    def __init__(self, url: str, service_key: str, bucket: str):
        self.base = url.rstrip("/") + "/storage/v1"
        self.bucket = bucket
        self.headers = {"Authorization": f"Bearer {service_key}", "apikey": service_key}

    def _object_url(self, path: str) -> str:
        return f"{self.base}/object/{self.bucket}/{quote(path)}"

    def upload(self, path: str, data: bytes, content_type: str) -> None:
        resp = requests.post(
            self._object_url(path),
            headers={**self.headers, "Content-Type": content_type or "application/octet-stream", "x-upsert": "false"},
            data=data,
            timeout=60,
        )
        if resp.status_code not in (200, 201):
            log.error("Supabase upload failed: %s", resp.status_code)
            raise StorageError("Storage upload failed")

    def download(self, path: str) -> bytes:
        resp = requests.get(
            f"{self.base}/object/authenticated/{self.bucket}/{quote(path)}",
            headers=self.headers,
            timeout=60,
        )
        if resp.status_code != 200:
            raise StorageError("Object not found")
        return resp.content

    def delete(self, path: str) -> None:
        resp = requests.delete(self._object_url(path), headers=self.headers, timeout=30)
        if resp.status_code not in (200, 204, 404):
            raise StorageError("Storage delete failed")

    def _list_objects(self, prefix: str, depth: int = 0) -> list[str]:
        """Recursively list object paths under a prefix (Supabase lists one folder level per call)."""
        if depth > 6:
            raise StorageError("Storage folder nesting is too deep")
        paths: list[str] = []
        offset = 0
        while True:
            listing = requests.post(
                f"{self.base}/object/list/{self.bucket}",
                headers=self.headers,
                json={"prefix": prefix.rstrip("/"), "limit": 100, "offset": offset},
                timeout=30,
            )
            if listing.status_code != 200:
                raise StorageError("Storage listing failed")
            items = listing.json()
            for item in items:
                name = item.get("name")
                if not name:
                    continue
                child = f"{prefix.rstrip('/')}/{name}"
                if item.get("id") is None:  # folder placeholder
                    paths.extend(self._list_objects(child, depth + 1))
                else:
                    paths.append(child)
            if len(items) < 100:
                return paths
            offset += 100

    def delete_prefix(self, prefix: str) -> None:
        names = self._list_objects(prefix)
        for start in range(0, len(names), 100):
            resp = requests.delete(
                f"{self.base}/object/{self.bucket}",
                headers=self.headers,
                json={"prefixes": names[start : start + 100]},
                timeout=30,
            )
            if resp.status_code not in (200, 204):
                raise StorageError("Storage delete failed")

    def signed_url(self, path: str, expires_in: int = 300) -> str | None:
        resp = requests.post(
            f"{self.base}/object/sign/{self.bucket}/{quote(path)}",
            headers=self.headers,
            json={"expiresIn": expires_in},
            timeout=15,
        )
        if resp.status_code != 200:
            raise StorageError("Could not create download link")
        signed = resp.json().get("signedURL")
        return f"{self.base}{signed}" if signed else None


def get_storage(config):
    url = config.get("SUPABASE_URL")
    key = config.get("SUPABASE_SERVICE_ROLE_KEY")
    if url and key:
        return SupabaseStorage(url, key, config["SUPABASE_BUCKET"])
    if config.get("ENV_NAME") == "production":
        raise StorageError("Supabase storage is not configured")
    return LocalStorage(config["LOCAL_STORAGE_DIR"])
