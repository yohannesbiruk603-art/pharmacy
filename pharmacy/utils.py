"""Small parsing helpers shared by the views."""
from datetime import date
from urllib.parse import urlparse

from flask import url_for


def parse_int(value, default=None):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def parse_float(value, default=None):
    try:
        number = round(float(str(value).strip().replace(",", "")), 2)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def parse_date(value):
    """Return an ISO date string (YYYY-MM-DD) or None."""
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except (TypeError, ValueError):
        return None


def safe_next(target, fallback="index"):
    """Only allow redirects to paths on this site."""
    if not target:
        return url_for(fallback)
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/") or target.startswith("//"):
        return url_for(fallback)
    return target
