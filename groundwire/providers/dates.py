from datetime import datetime
from email.utils import parsedate_to_datetime


def parse_published_date(value):
    """Parse ISO-8601 or HTTP/RFC-style provider dates without failing a search."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None

    cleaned = value.strip()
    if not cleaned:
        return None
    normalized = cleaned.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        try:
            return parsedate_to_datetime(cleaned)
        except (TypeError, ValueError, OverflowError):
            return None
