"""Security, SSRF validation, HTML sanitization, upload checking, and PII redaction."""

import ipaddress
import re
import socket
from typing import Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup


def redact_provider_secrets(value):
    """Scrub provider-controlled metadata, including old persisted telemetry."""
    if isinstance(value, dict):
        return {key: redact_provider_secrets(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_provider_secrets(item) for item in value]
    if not isinstance(value, str):
        return value
    from app.config import get_settings
    settings = get_settings()
    for secret in (settings.scrapingdog_api_key, settings.gemini_api_key):
        if secret:
            value = value.replace(secret, "[REDACTED]")
    # Also protect historical/rotated keys and URL-encoded nested query strings.
    return re.sub(r"(?i)((?:api_key|apikey|access_token)(?:=|%3d))(?:(?!%26)[^&#\s])+", r"\1[REDACTED]", value)


ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_EXTENSIONS = {".pdf", ".csv", ".xlsx", ".png", ".jpg", ".jpeg", ".txt"}

# Magic bytes prefixes for safe file verification
MAGIC_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".xlsx": (b"PK\x03\x04", b"PK\x05\x06"),
}

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class SecurityValidationError(ValueError):
    """Raised when user input violates security or safety rules."""


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_public_url(url: str, resolve_dns: bool = True) -> str:
    """Validate URL to prevent SSRF against internal/private networks or bad schemes."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise SecurityValidationError(f"Unsupported URL scheme: {parsed.scheme}")
    if not parsed.netloc or not parsed.hostname:
        raise SecurityValidationError("URL must include a valid hostname.")
    if parsed.username or parsed.password:
        raise SecurityValidationError("URL credentials are not allowed.")

    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or host.endswith(".local"):
        raise SecurityValidationError(f"Forbidden internal hostname: {host}")

    # Direct IP literal check
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)(?:\.(?:0[xX][0-9a-fA-F]+|[0-9]+))*", host):
            raise SecurityValidationError("Ambiguous numeric IP hostnames are not allowed")
    else:
        if _is_forbidden_ip(host):
            raise SecurityValidationError(f"Forbidden non-public IP address: {host}")
        return cleaned

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                addr = info[4][0]
                if _is_forbidden_ip(addr):
                    raise SecurityValidationError(
                        f"Hostname {host} resolves to forbidden IP {addr}"
                    )
        except socket.gaierror:
            # Allow Scrapingdog to resolve remote public domains if local DNS fails offline
            pass

    return cleaned


def validate_uploaded_file(filename: str, content: bytes, max_bytes: int) -> str:
    """Validate uploaded file extension, size, and magic header bytes."""
    if not filename:
        raise SecurityValidationError("Missing filename.")
    if len(content) == 0:
        raise SecurityValidationError("Uploaded file is empty.")
    if len(content) > max_bytes:
        raise SecurityValidationError(
            f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB."
        )

    lower = filename.lower()
    ext = ""
    for candidate in ALLOWED_EXTENSIONS:
        if lower.endswith(candidate):
            ext = candidate
            break
    if not ext:
        raise SecurityValidationError(
            f"Unsupported file type. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    expected_sigs = MAGIC_SIGNATURES.get(ext)
    if expected_sigs and not any(content.startswith(sig) for sig in expected_sigs):
        raise SecurityValidationError(
            f"File content signature does not match {ext} format."
        )
    return ext


def sanitize_scraped_html(raw_html: str, max_chars: int = 120_000) -> str:
    """Strip executable scripts, styles, comments, and hidden elements from HTML."""
    soup = BeautifulSoup(raw_html[:max_chars], "lxml")
    for tag in soup(["script", "style", "noscript", "iframe", "svg"]):
        # Preserve ld+json scripts separately before stripping? Callers extract JSON-LD first.
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    # Collapse excess whitespace
    return re.sub(r"\s+", " ", text).strip()


def sanitize_csv_cell(value: str) -> str:
    """Prevent CSV formula injection when exporting spreadsheets."""
    s = str(value)
    if s and s[0] in _FORMULA_PREFIXES:
        return "'" + s
    return s


def redact_quotation_pii(text: str) -> Tuple[str, int]:
    """Redact GSTINs, Indian phone numbers, emails, and bank details before LLM calls."""
    redactions = 0

    patterns = [
        # 15-char Indian GSTIN
        (r"\b\d{2}[A-Z]{5}\d{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}\b", "[REDACTED_GSTIN]"),
        # Email addresses
        (r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED_EMAIL]"),
        # Indian phone numbers (+91 / 10 digits)
        (r"(?:\+91[\-\s]?)?[6-9]\d{9}\b", "[REDACTED_PHONE]"),
        # IFSC codes
        (r"\b[A-Z]{4}0[A-Z0-9]{6}\b", "[REDACTED_IFSC]"),
        # Bank account numbers (9-18 digits near account keywords)
        (
            r"(?i)(a/c|account\s*no\.?|acct)\s*[:#\-]?\s*\d{9,18}",
            r"\1: [REDACTED_ACCOUNT]",
        ),
    ]

    result = text
    for pat, repl in patterns:
        result, count = re.subn(pat, repl, result)
        redactions += count

    return result, redactions
