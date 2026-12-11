"""Read reviewed members from a bounded ZIP archive without writing them to disk."""

from io import BytesIO
import stat
import unicodedata
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

from .acquisition import AcquisitionError


def read_zip_members(
    data: bytes, *, label: str, expected_names: tuple[str, ...] | None = None, max_total_bytes: int = 32 * 1024 * 1024,
) -> dict[str, bytes]:
    """Validate the entire member inventory before reading regular files in memory."""
    if not data.startswith(b"PK\x03\x04"):
        raise AcquisitionError(f"{label} is not a supported nonempty ZIP archive")
    try:
        with ZipFile(BytesIO(data)) as archive:
            members = archive.infolist()
            if not 1 <= len(members) <= 128:
                raise AcquisitionError(f"{label} has an invalid archive member count")
            distinct = set()
            remaining = max_total_bytes
            for member in members:
                name = member.orig_filename
                if (member.filename != name or any(ch in name for ch in "\\:\x00") or any(ord(ch) < 32 for ch in name)
                        or any(part in {"", ".", ".."} for part in name.split("/"))
                        or (member.create_system == 3 and stat.S_IFMT(member.external_attr >> 16)
                            not in {0, stat.S_IFREG})):
                    raise AcquisitionError(f"{label} contains an unsafe archive member")
                if not 0 <= member.header_offset < len(data):
                    raise AcquisitionError(f"{label} contains an invalid archive member offset")
                key = unicodedata.normalize("NFC", name).casefold()
                if key in distinct:
                    raise AcquisitionError(f"{label} contains duplicate or ambiguous archive members")
                distinct.add(key)
                if member.flag_bits & 1 or member.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
                    raise AcquisitionError(f"{label} uses unsupported archive encryption or compression")
                remaining -= member.file_size
                if remaining < 0:
                    raise AcquisitionError(f"{label} exceeds the archive extraction limit")
            if expected_names is not None and {member.filename for member in members} != set(expected_names):
                raise AcquisitionError(f"{label} archive member inventory differs from the reviewed files")
            result = {}
            for member in members:
                with archive.open(member) as stream:
                    content = stream.read(member.file_size + 1)
                if len(content) != member.file_size:
                    raise AcquisitionError(f"{label} contains an incomplete archive member")
                result[member.filename] = content
            return result
    except (BadZipFile, EOFError, NotImplementedError, UnicodeError, zlib.error):
        raise AcquisitionError(f"{label} contains a malformed ZIP archive or member") from None
