import base64
import hashlib
import hmac
import uuid

from app.core.config import get_settings


def _signature(ticket_id: uuid.UUID, event_id: uuid.UUID) -> str:
    message = f"{ticket_id}:{event_id}".encode()
    mac = hmac.new(get_settings().qr_secret.encode(), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()  # URL-safe, no '=' padding


def make_qr_token(ticket_id: uuid.UUID, event_id: uuid.UUID) -> str:
    """What the QR code contains. Deterministic, so nothing needs to be stored."""
    return f"{ticket_id}.{_signature(ticket_id, event_id)}"


def split_qr_token(token: str) -> tuple[uuid.UUID, str] | None:
    """Syntax check only. A token that parses is NOT proven genuine yet."""
    ticket_part, dot, signature = token.strip().partition(".")
    if not dot or not signature or len(signature) > 64:
        return None
    try:
        return uuid.UUID(ticket_part), signature
    except ValueError:
        return None


def signature_matches(ticket_id: uuid.UUID, event_id: uuid.UUID, signature: str) -> bool:
    return hmac.compare_digest(_signature(ticket_id, event_id).encode(), signature.encode())


def normalize_ticket_code(raw: str | None) -> str | None:
    """Staff type codes by hand: accept lowercase, spaces, missing dashes. Returns 'XXXX-XXXX-XXXX' or None."""
    cleaned = "".join(ch for ch in (raw or "").upper() if ch.isalnum())
    if len(cleaned) != 12:
        return None
    return "-".join(cleaned[i : i + 4] for i in (0, 4, 8))