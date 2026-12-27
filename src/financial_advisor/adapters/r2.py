"""Cloudflare R2 adapter for Sao lưu: the S3-compatible API, signed with Signature Version 4."""

import base64
import hashlib
import hmac
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from urllib.parse import quote
from xml.etree import ElementTree

import httpx

from financial_advisor.ports import BackupStoreError, StoredBackup

REGION = "auto"  # R2's only region
_XML = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def signature(
    method: str, path: str, query: str, headers: Mapping[str, str], secret: str, region: str
) -> str:
    """``headers`` are all signed: lower-case names, with x-amz-date and x-amz-content-sha256."""
    lines = [f"{name}:{headers[name]}" for name in sorted(headers)]
    canonical = "\n".join(
        [method, path, query, *lines, "", _signed(headers), headers["x-amz-content-sha256"]]
    )
    at = headers["x-amz-date"]
    to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            at,
            _scope(at, region),
            hashlib.sha256(canonical.encode()).hexdigest(),
        ]
    )
    key = f"AWS4{secret}".encode()
    for part in _scope(at, region).split("/"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()


def _signed(headers: Mapping[str, str]) -> str:
    return ";".join(sorted(headers))


def _scope(at: str, region: str) -> str:
    return f"{at[:8]}/{region}/s3/aws4_request"


class R2Store:
    """The Sao lưu in one private bucket. It never lists outside the bot's own prefix."""

    def __init__(
        self,
        endpoint: str,
        bucket: str,
        key_id: str,
        secret: str,
        prefix: str,
        *,
        http: httpx.Client | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._endpoint = httpx.URL(endpoint)
        self._bucket = bucket
        self._key_id = key_id
        self._secret = secret
        self._prefix = prefix
        self._http = http or httpx.Client(timeout=30)
        self._now = now

    def put(self, name: str, content: bytes) -> None:
        md5 = base64.b64encode(hashlib.md5(content, usedforsecurity=False).digest()).decode()
        self._send("PUT", name, content=content, extra={"content-md5": md5})

    def stored(self) -> list[StoredBackup]:
        found: list[StoredBackup] = []
        params = {"list-type": "2", "prefix": self._prefix}
        while True:
            response = self._send("GET", "", params)
            try:
                page = ElementTree.fromstring(response.content)
                if page.tag != f"{_XML}ListBucketResult":
                    raise ValueError(page.tag)
                found += [
                    StoredBackup(
                        _text(item, "Key"),
                        int(_text(item, "Size")),
                        _text(item, "ETag").strip('"').lower(),
                    )
                    for item in page.iter(f"{_XML}Contents")
                ]
                if page.findtext(f"{_XML}IsTruncated") != "true":
                    return found
                params["continuation-token"] = _text(page, "NextContinuationToken")
            except (ElementTree.ParseError, ValueError) as exc:
                raise BackupStoreError("R2: unreadable listing") from exc

    def delete(self, name: str) -> None:
        self._send("DELETE", name)

    def _send(
        self,
        method: str,
        name: str,
        params: Mapping[str, str] | None = None,
        *,
        content: bytes = b"",
        extra: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        path = quote(f"/{self._bucket}/{name}" if name else f"/{self._bucket}")
        query = "&".join(
            f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in sorted((params or {}).items())
        )
        headers = {
            "host": self._endpoint.netloc.decode(),
            "x-amz-content-sha256": hashlib.sha256(content).hexdigest(),
            "x-amz-date": f"{self._now():%Y%m%dT%H%M%SZ}",
            **(extra or {}),
        }
        signed = signature(method, path, query, headers, self._secret, REGION)
        headers["authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self._key_id}/{_scope(headers['x-amz-date'], REGION)}, "
            f"SignedHeaders={_signed(headers)}, Signature={signed}"
        )
        url = self._endpoint.copy_with(raw_path=f"{path}?{query}".rstrip("?").encode())
        try:
            response = self._http.request(method, url, headers=headers, content=content)
        except httpx.HTTPError as exc:
            raise BackupStoreError(f"R2: {type(exc).__name__}") from exc
        if not response.is_success:
            raise BackupStoreError(f"R2: {response.status_code} {_error_code(response)}".strip())
        return response


def _text(item: ElementTree.Element, name: str) -> str:
    value = item.findtext(f"{_XML}{name}")
    if not value:
        raise ValueError(f"no {name}")
    return value


def _error_code(response: httpx.Response) -> str:
    """R2's short reason, such as AccessDenied."""
    try:
        return ElementTree.fromstring(response.content).findtext("Code") or ""
    except ElementTree.ParseError:
        return ""
