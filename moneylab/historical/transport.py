"""Bounded HTTP acquisition. Analytical code does not use this module."""

from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
import http.client
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .acquisition import AcquisitionError, RequestPlan


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A redirect can carry credentials or change which publisher supplied the bytes.
        return None


class HttpTransport:
    def __init__(self, *, timeout=20, max_bytes=None, max_retry_delay=15, opener=None, pause=sleep):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_retry_delay = max_retry_delay
        self.opener = build_opener(_NoRedirect()) if opener is None else opener
        self.pause = pause

    def _retry_delay(self, header, default):
        if not header:
            return default
        try:
            return max(0, int(header))
        except ValueError:
            try:
                return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                return self.max_retry_delay + 1

    def fetch(self, plan: RequestPlan) -> bytes:
        headers = {"User-Agent": "MoneyLab historical research"}
        limit = self.max_bytes if self.max_bytes is not None else (plan.max_bytes or 8 * 1024 * 1024)
        if plan.max_bytes is not None:
            limit = min(limit, plan.max_bytes)
        if plan.body is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(plan.retries + 1):
            delay = 2**attempt
            try:
                request = Request(plan.url, data=plan.body, headers=headers)
                with self.opener.open(request, timeout=self.timeout) as response:
                    length = response.headers.get("Content-Length")
                    if length is not None and (not length.isdecimal() or len(length) > 12):
                        raise AcquisitionError(f"{plan.label} returned an invalid content length")
                    if length is not None and int(length) > limit:
                        raise AcquisitionError(f"{plan.label} exceeded the response size limit")
                    data = response.read(limit + 1)
                    if len(data) > limit:
                        raise AcquisitionError(f"{plan.label} exceeded the response size limit")
                    if length is not None and int(length) != len(data):
                        raise AcquisitionError(f"{plan.label} returned an incomplete response")
                    return data
            except HTTPError as exc:
                status = exc.code
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                exc.close()
                reason = f"{plan.label} returned HTTP {status}"
                if status not in {408, 429, 500, 502, 503, 504}:
                    raise AcquisitionError(reason) from None
                if status == 429 and retry_after is None:
                    raise AcquisitionError(f"{reason} with no retry time; try again later") from None
                delay = self._retry_delay(retry_after, delay)
            except (TimeoutError, URLError, OSError, http.client.HTTPException) as exc:
                timed_out = isinstance(getattr(exc, "reason", exc), TimeoutError)
                reason = f"{plan.label} {'timed out' if timed_out else 'could not be reached or read completely'}"
            if attempt == plan.retries or delay > self.max_retry_delay:
                raise AcquisitionError(reason) from None
            self.pause(delay)
        raise AssertionError("request retry budget must be nonnegative")
