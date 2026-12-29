"""Input checks shared by the API and local workers."""
import hashlib
import hmac
import io
import ipaddress
from pathlib import PureWindowsPath
import re
import socket
import stat
import time
from urllib.parse import urlsplit
import zipfile

from lxml import etree

from .schemas import ErrorCode, StructuredError

MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 500
MAX_COMPRESSION_RATIO = 100
STREAM_TTL = 15 * 60


class SecurityError(ValueError):
    def __init__(self, code: ErrorCode, message: str):
        self.code = code
        self.error = StructuredError(code=code, message=message)
        super().__init__(f"{code.name}: {message}")


def safe_relative_path(name: str) -> bool:
    # Apply Windows restrictions on all platforms, including drive-relative
    # paths, alternate data streams, devices and trailing-dot aliases.
    path = PureWindowsPath(name)
    return bool(name) and not path.anchor and all(
        part and not part.endswith((".", " ")) and ":" not in part
        and "\x00" not in part and not PureWindowsPath(part).is_reserved()
        for part in name.replace("\\", "/").split("/")
    )


def validate_zip(raw_bytes: bytes) -> list[str]:
    """Check the central directory without inflating any entry."""
    code = ErrorCode.E103_ARCHIVE_BOMB
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
            members = archive.infolist()
            if len(members) > MAX_ARCHIVE_MEMBERS:
                raise SecurityError(code, "Too many entries")
            names = []
            seen = set()
            total = 0
            for item in members:
                name = item.orig_filename.replace("\\", "/").removesuffix("/")
                key = name.casefold()
                if (not safe_relative_path(name) or key in seen
                        or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1):
                    raise SecurityError(code, "Unsafe archive entry")
                seen.add(key)
                total += item.file_size
                if (total > MAX_ARCHIVE_BYTES
                        or item.file_size > MAX_COMPRESSION_RATIO * item.compress_size):
                    raise SecurityError(code, "Archive expansion limit exceeded")
                if not item.is_dir():
                    names.append(name)
            return names
    except (zipfile.BadZipFile, UnicodeError, NotImplementedError) as exc:
        raise SecurityError(code, "Invalid archive") from exc


def safe_parse_xml(raw_bytes: bytes) -> etree._Element:
    code = ErrorCode.E104_UNSAFE_XML
    # Stripping NULs for the scan also covers UTF-16/32 in both byte orders.
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", raw_bytes.replace(b"\x00", b""), re.I):
        raise SecurityError(code, "DTD and entity declarations are forbidden")
    parser = etree.XMLParser(resolve_entities=False, no_network=True,
                             load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(raw_bytes, parser=parser)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise SecurityError(code, "Malformed XML") from exc
    if root.getroottree().docinfo.doctype:
        raise SecurityError(code, "DTD is forbidden")
    return root


def detect_format(raw_bytes: bytes) -> str:
    """Identify a format by content only. Full decoding belongs to ingestion."""
    for signature, kind in (
        (b"%PDF-", "pdf"), (b"\x89PNG\r\n\x1a\n", "png"),
        (b"\xff\xd8\xff", "jpg"), (b"II*\x00", "tiff"), (b"MM\x00*", "tiff"),
        (b"II+\x00", "tiff"), (b"MM\x00+", "tiff"),
        (b"BCFS", "gpx"), (b"BCFZ", "gpx"),
    ):
        if raw_bytes.startswith(signature):
            return kind
    if raw_bytes.startswith(b"RIFF") and raw_bytes[8:12] == b"WEBP":
        return "webp"
    if raw_bytes[4:8] == b"ftyp":
        brand = raw_bytes[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis"):
            return "heic"
        if brand in (b"mif1", b"msf1", b"heif"):
            return "heif"
    if match := re.match(rb"[\x01-\x1e]FICHIER GUITAR PRO v([345])\.", raw_bytes):
        return "gp" + match[1].decode("ascii")
    if raw_bytes.startswith(b"PK"):
        names = {name.casefold() for name in validate_zip(raw_bytes)}
        if "content/score.gpif" in names:
            return "gp"
        if any(name.endswith(".mscx") for name in names):
            return "mscz"
        if "meta-inf/container.xml" in names and any(
            name.endswith((".xml", ".musicxml")) and not name.startswith("meta-inf/")
            for name in names
        ):
            return "mxl"
    else:
        prefix = raw_bytes[:8192].removeprefix(b"\xef\xbb\xbf").lstrip()
        if prefix.startswith((b"<", b"\xfe\xff", b"\xff\xfe", b"\x00<", b"\x00\x00")):
            tag = etree.QName(safe_parse_xml(raw_bytes)).localname
            if tag in ("score-partwise", "score-timewise"):
                return "musicxml"
            if tag in ("mei", "meiCorpus"):
                return "mei"
            if tag == "museScore":
                return "mscx"
        elif prefix.startswith(b"%abc") or (
            re.search(rb"(?m)^X:\s*\d+", prefix) and re.search(rb"(?m)^K:", prefix)
        ):
            return "abc"
        elif re.search(rb"(?m)(?:^|\t)\*\*kern(?:\t|\r?$)", prefix):
            return "krn"
    raise SecurityError(ErrorCode.E101_UNSUPPORTED_FORMAT, "Unrecognized file signature")


def compute_content_hash(raw_bytes: bytes) -> str:
    return hashlib.sha256(raw_bytes).hexdigest()


def sign_webhook_hmac(payload: bytes, secret: str | bytes) -> str:
    if not secret:
        raise ValueError("Missing signing secret")
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    return hmac.digest(key, payload, "sha256").hex()


def _public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip.sixtofour or ip.teredo or ip.is_site_local:
            return False
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved
            and not ip.is_loopback and not ip.is_link_local
            and str(ip) != "168.63.129.16")  # Azure platform virtual IP


def validate_webhook_url_ssrf(url: str) -> tuple[str, ...]:
    """Return vetted addresses for connection pinning. Do not follow redirects."""
    try:
        if "\\" in url or re.search(r"[\x00-\x20\x7f]", url):
            raise ValueError
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme not in ("http", "https") or not host or "%" in host
                or parts.username is not None or parts.port == 0):
            raise ValueError
        port = parts.port or (443 if parts.scheme == "https" else 80)
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = tuple(dict.fromkeys(result[4][0] for result in results))
        if not addresses or not all(map(_public_address, addresses)):
            raise ValueError
        return addresses
    except (OSError, ValueError, OverflowError) as exc:
        raise SecurityError(ErrorCode.E503_WEBHOOK_SSRF_BLOCKED,
                            "Invalid, unresolved or non-public webhook target") from exc


def _stream_mac(job_id: str, expires: int, secret: str | bytes) -> str:
    return sign_webhook_hmac(f"sse:v1:{expires}:{job_id}".encode("utf-8"), secret)


def sign_stream_token(job_id: str, secret: str | bytes, *, now: int | None = None) -> str:
    expires = (int(time.time()) if now is None else now) + STREAM_TTL
    return f"{expires}.{_stream_mac(job_id, expires, secret)}"


def verify_stream_token(token: str, job_id: str, secret: str | bytes,
                        *, now: int | None = None) -> bool:
    if not secret or not re.fullmatch(r"[1-9][0-9]{0,11}\.[a-f0-9]{64}", token):
        return False
    expiry, signature = token.split(".")
    expires = int(expiry)
    current = int(time.time()) if now is None else now
    return (current < expires <= current + STREAM_TTL
            and hmac.compare_digest(signature, _stream_mac(job_id, expires, secret)))
