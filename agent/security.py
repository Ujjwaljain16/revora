"""Small server-side advisor sessions; visitor cookies never grant advisor access."""
import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field

ADVISOR_COOKIE = "revora_advisor_session"


def secure_equal(supplied: str, expected: str) -> bool:
    """Constant-time byte comparison also handles invalid non-ASCII credentials."""
    try:
        return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))
    except UnicodeError:
        return False


class AdvisorLogin(BaseModel):
    token: str = Field(min_length=1, max_length=512)


def advisor_authorized(request: Request) -> bool:
    cfg = request.app.state.settings
    token = request.headers.get("X-Revora-Advisor-Token", "")
    if cfg.advisor_auth_token and token and secure_equal(token, cfg.advisor_auth_token):
        return True
    cookie = request.cookies.get(ADVISOR_COOKIE, "")
    try:
        expires, nonce, signature = cookie.split(".")
        expected = hmac.new(cfg.advisor_auth_token.encode(), f"{expires}.{nonce}".encode(), hashlib.sha256).hexdigest()
        return bool(cfg.advisor_auth_token and int(expires) > time.time() and secure_equal(signature, expected))
    except (ValueError, TypeError):
        return False


def advisor_login(request: Request, response: Response, body: AdvisorLogin):
    cfg = request.app.state.settings
    if not cfg.advisor_auth_token or not secure_equal(body.token, cfg.advisor_auth_token):
        raise HTTPException(403, "Invalid advisor credentials.")
    payload = f"{int(time.time()) + 28800}.{secrets.token_hex(16)}"
    signature = hmac.new(cfg.advisor_auth_token.encode(), payload.encode(), hashlib.sha256).hexdigest()
    response.set_cookie(ADVISOR_COOKIE, f"{payload}.{signature}", max_age=28800, httponly=True,
                        secure=cfg.is_public_mode, samesite="strict", path="/")
    return {"authorized": True}
