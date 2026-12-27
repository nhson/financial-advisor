"""R2 adapter contract: signed S3 requests, and how responses map (feat-013, spec #61).

The signatures come from Amazon's published Signature Version 4 examples (S3 API reference,
"Authenticating Requests: Using the Authorization Header"); R2 speaks the same protocol.
"""

import base64
import hashlib
from datetime import UTC, datetime

import httpx
import pytest

from financial_advisor.adapters.r2 import R2Store, signature
from financial_advisor.config import load_backup_settings
from financial_advisor.ports import BackupStoreError, StoredBackup

EMPTY = hashlib.sha256(b"").hexdigest()
AWS = {
    "host": "examplebucket.s3.amazonaws.com",
    "x-amz-content-sha256": EMPTY,
    "x-amz-date": "20130524T000000Z",
}
NOW = datetime(2026, 12, 27, 20, 0, tzinfo=UTC)
ENDPOINT = "https://account.r2.cloudflarestorage.com"


@pytest.mark.parametrize(
    ("path", "query", "extra", "expected"),
    [
        (
            "/",
            "max-keys=2&prefix=J",
            {},
            "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7",
        ),
        (
            "/test.txt",
            "",
            {"range": "bytes=0-9"},
            "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41",
        ),
    ],
)
def test_the_published_signature_examples(
    path: str, query: str, extra: dict[str, str], expected: str
) -> None:
    secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    assert signature("GET", path, query, AWS | extra, secret, "us-east-1") == expected


class Server:
    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0)


def store(server: Server) -> R2Store:
    return R2Store(
        ENDPOINT,
        "backups",
        "key-id",
        "very-secret",
        "financial-advisor/",
        http=httpx.Client(transport=httpx.MockTransport(server)),
        now=lambda: NOW,
    )


def test_put_sends_a_signed_request_with_checksums() -> None:
    server = Server(httpx.Response(200))
    store(server).put("financial-advisor/2026-12-28-v11.db.age", b"locked")
    (request,) = server.requests
    assert request.method == "PUT"
    assert str(request.url) == f"{ENDPOINT}/backups/financial-advisor/2026-12-28-v11.db.age"
    assert request.content == b"locked"
    assert request.headers["x-amz-content-sha256"] == hashlib.sha256(b"locked").hexdigest()
    assert (
        request.headers["content-md5"] == base64.b64encode(hashlib.md5(b"locked").digest()).decode()
    )
    signed = request.headers["authorization"]
    assert signed.startswith(
        "AWS4-HMAC-SHA256 Credential=key-id/20261227/auto/s3/aws4_request, "
        "SignedHeaders=content-md5;host;x-amz-content-sha256;x-amz-date, Signature="
    )
    assert "very-secret" not in signed


def page(names: list[str], more: str = "") -> httpx.Response:
    items = "".join(
        f"<Contents><Key>{n}</Key><Size>6</Size><ETag>&quot;ABC1&quot;</ETag></Contents>"
        for n in names
    )
    token = f"<NextContinuationToken>{more}</NextContinuationToken>" if more else ""
    return httpx.Response(
        200,
        text='<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<IsTruncated>{'true' if more else 'false'}</IsTruncated>{items}{token}"
        "</ListBucketResult>",
    )


def test_listing_follows_every_page() -> None:
    server = Server(page(["financial-advisor/a"], more="next/+="), page(["financial-advisor/b"]))
    assert store(server).stored() == [
        StoredBackup("financial-advisor/a", 6, "abc1"),
        StoredBackup("financial-advisor/b", 6, "abc1"),
    ]
    first, second = server.requests
    assert dict(first.url.params) == {"list-type": "2", "prefix": "financial-advisor/"}
    assert second.url.params["continuation-token"] == "next/+="
    assert b"continuation-token=next%2F%2B%3D" in second.url.query


def test_delete() -> None:
    server = Server(httpx.Response(204))
    store(server).delete("financial-advisor/a")
    (request,) = server.requests
    assert (request.method, request.url.path) == ("DELETE", "/backups/financial-advisor/a")


def test_a_refusal_names_the_reason_and_no_secret() -> None:
    server = Server(
        httpx.Response(403, text="<Error><Code>AccessDenied</Code><Message>x</Message></Error>")
    )
    with pytest.raises(BackupStoreError, match="403 AccessDenied") as error:
        store(server).stored()
    assert "very-secret" not in str(error.value) and "key-id" not in str(error.value)


@pytest.mark.parametrize("body", ["", "<html>", "<ListBucketResult/>x"])
def test_an_unreadable_listing_is_an_error(body: str) -> None:
    with pytest.raises(BackupStoreError):
        store(Server(httpx.Response(200, text=body))).stored()


def test_a_network_error_is_an_error() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    r2 = R2Store(
        ENDPOINT,
        "b",
        "k",
        "s",
        "financial-advisor/",
        http=httpx.Client(transport=httpx.MockTransport(broken)),
    )
    with pytest.raises(BackupStoreError, match="ConnectTimeout"):
        r2.delete("financial-advisor/a")


# --- the settings -------------------------------------------------------------------------------

GOOD = {
    "BACKUP_R2_ENDPOINT": ENDPOINT,
    "BACKUP_R2_BUCKET": "backups",
    "BACKUP_R2_ACCESS_KEY_ID": "key-id",
    "BACKUP_R2_SECRET_ACCESS_KEY": "very-secret",
}


@pytest.fixture
def good() -> dict[str, str]:
    from pyrage import x25519

    return GOOD | {"BACKUP_AGE_PUBLIC_KEY": str(x25519.Identity.generate().to_public())}


def test_all_settings_turn_it_on_and_none_leaves_it_off(good: dict[str, str]) -> None:
    on = load_backup_settings(good)
    assert on.complete and on.problems == ()
    assert "very-secret" not in repr(on)
    off = load_backup_settings({})
    assert not off.complete and off.problems == ()


def test_the_endpoint_may_carry_the_bucket_as_cloudflare_shows_it(good: dict[str, str]) -> None:
    on = load_backup_settings(good | {"BACKUP_R2_ENDPOINT": ENDPOINT + "/backups/"})
    assert on.complete and on.endpoint == ENDPOINT


@pytest.mark.parametrize("name", [*GOOD, "BACKUP_AGE_PUBLIC_KEY"])
def test_a_missing_one_is_named(good: dict[str, str], name: str) -> None:
    half = load_backup_settings(good | {name: " "})
    assert not half.complete and half.problems == (name,)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BACKUP_AGE_PUBLIC_KEY", "age1nonsense"),
        ("BACKUP_AGE_PUBLIC_KEY", "age1pq1" + "q" * 1900),  # what age-keygen makes by default
        ("BACKUP_R2_ENDPOINT", "http://account.r2.cloudflarestorage.com"),
        ("BACKUP_R2_ENDPOINT", ENDPOINT + "/other"),
        ("BACKUP_R2_ENDPOINT", "https://[abc"),
        ("BACKUP_R2_ENDPOINT", "https://a.com:xx"),
        ("BACKUP_R2_ENDPOINT", "https://me:pass@a.com"),
    ],
)
def test_a_wrong_one_is_named_by_name_only(good: dict[str, str], name: str, value: str) -> None:
    half = load_backup_settings(good | {name: value})
    assert not half.complete and half.problems == (name,)
    assert value not in repr(half)


def test_a_private_key_pasted_by_mistake_is_refused_and_never_shown(good: dict[str, str]) -> None:
    from pyrage import x25519

    private = str(x25519.Identity.generate())
    half = load_backup_settings(good | {"BACKUP_AGE_PUBLIC_KEY": private})
    assert half.problems == ("BACKUP_AGE_PUBLIC_KEY",)
    assert private not in repr(half)
