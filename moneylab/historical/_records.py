"""Canonical record conventions for historical data."""

from datetime import datetime, timezone
from hashlib import sha256
import re
from typing import Self
from urllib.parse import parse_qsl, urlsplit

from moneylab import _codec
from moneylab.domain.values import Revision


class HistoricalDataError(ValueError):
    """A historical data contract, import, or stored record is invalid."""


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def require_digest(value: str) -> None:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise HistoricalDataError("expected a lowercase SHA-256 content ID")


def require_revision(value) -> None:
    if not isinstance(value, Revision):
        raise HistoricalDataError("expected a versioned reference")


def utc_timestamp(value: str) -> str:
    if not isinstance(value, str) or "T" not in value:
        raise HistoricalDataError("expected an ISO timestamp with an explicit timezone")
    try:
        moment = datetime.fromisoformat(value)
        if moment.utcoffset() is None:
            raise ValueError("timezone required")
        return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError) as exc:
        raise HistoricalDataError("expected an ISO timestamp with an explicit timezone") from exc


def public_url(value: str | None) -> None:
    """Allow public locators and keep authentication out of provenance."""
    if value is None:
        return
    if not isinstance(value, str) or any(ord(ch) < 33 or ch == "\\" for ch in value):
        raise HistoricalDataError("expected a public HTTP(S) URL")
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise HistoricalDataError("expected a public HTTP(S) URL") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HistoricalDataError("expected a public HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise HistoricalDataError("provenance URLs must be free of credentials")
    parameters = parse_qsl(parsed.query, keep_blank_values=True)
    parameters.extend(parse_qsl(parsed.fragment, keep_blank_values=True))
    for key, _ in parameters:
        key = re.sub(r"[^a-z0-9]", "", key.casefold())
        if (key in {"key", "auth", "authkey", "code", "sig", "jwt", "session"}
                or any(part in key for part in ("token", "apikey", "subscriptionkey", "secret",
                                               "signature", "password", "credential", "authorization", "xamz"))):
            raise HistoricalDataError("provenance URLs must be free of credentials")


class CanonicalRecord:
    __slots__ = ("_content_id",)

    def to_json(self) -> str:
        return _codec.dumps(self)

    @classmethod
    def from_json(cls, payload: str) -> Self:
        try:
            return _codec.loads(payload, cls)
        except HistoricalDataError:
            raise
        except (TypeError, ValueError) as exc:
            raise HistoricalDataError(str(exc)) from exc

    @property
    def content_id(self) -> str:
        # All canonical records are frozen. The private memo is outside their schema.
        try:
            return self._content_id
        except AttributeError:
            value = digest(self.to_json().encode("utf-8"))
            object.__setattr__(self, "_content_id", value)
            return value
