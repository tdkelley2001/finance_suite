"""Private single-writer files. SHA-256 detects damage, not malicious replacement."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from moneylab.historical._records import digest

from .jobs import Run, validate_resume


def load(path, job):
    expected, sep, payload = Path(path).read_bytes().partition(b"\n")
    if not sep or digest(payload).encode() != expected:
        raise ValueError("checkpoint digest mismatch")
    snapshot = Run.from_json(payload.decode("utf8"))
    if snapshot.content_id.encode() != expected:
        raise ValueError("noncanonical checkpoint")
    validate_resume(snapshot, job)
    return snapshot


class Writer:
    """Use a fresh destination per attempt. Only replace our own progress file."""

    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            raise FileExistsError(self.path)
        self.first = True

    def save(self, snapshot):
        payload = snapshot.to_json().encode()
        temp = NamedTemporaryFile(dir=self.path.parent, delete=False)
        try:
            with temp:
                temp.write(digest(payload).encode()+b"\n"+payload)
                temp.flush()
                os.fsync(temp.fileno())
            if self.first:
                os.link(temp.name, self.path)
                self.first = False
            else:
                os.replace(temp.name, self.path)
        finally:
            Path(temp.name).unlink(missing_ok=True)
