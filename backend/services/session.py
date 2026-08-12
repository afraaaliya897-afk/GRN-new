"""Anonymous per-browser session identity.

No login system per spec section 10 ("no auth unless specifically requested"), but the
concurrency-fairness (queue_manager) and rate-limiting logic both need *some* notion of "who
is this" to keep one person's batch from starving another's. A cookie-based anonymous id is
the minimal seam that does that today and can be swapped for a real logged-in user id later
without changing any of the call sites that take a session_id string.
"""
import uuid

from fastapi import Request, Response

from backend.services.rate_limit import SESSION_COOKIE_NAME

ONE_YEAR_SECONDS = 60 * 60 * 24 * 365


def get_or_create_session_id(request: Request, response: Response) -> str:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_id:
        session_id = uuid.uuid4().hex
        response.set_cookie(
            SESSION_COOKIE_NAME,
            session_id,
            max_age=ONE_YEAR_SECONDS,
            httponly=True,
            samesite="lax",
        )
    return session_id
