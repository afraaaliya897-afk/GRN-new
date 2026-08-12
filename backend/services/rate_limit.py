"""Per-session (falling back to per-IP) rate limiting, per spec section 6 — generous enough
not to interfere with normal 2-3 person use, just a guard against accidental repeated re-upload
of a large batch.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

SESSION_COOKIE_NAME = "grn_session"


def session_or_ip_key(request: Request) -> str:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    return session_id or get_remote_address(request)


limiter = Limiter(key_func=session_or_ip_key)
