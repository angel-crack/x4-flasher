"""Authentication: who is calling.

Auth0 issues the access token; we only verify it (signature, issuer, audience,
expiry) and then check the caller against ALLOWED_EMAILS. All data is keyed by
the Auth0 subject (`sub`).
"""

import logging
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from .config import Settings, get_settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Principal:
    sub: str
    email: str | None


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"})


class TokenVerifier:
    """Verifies RS256 access tokens against the tenant's JWKS (keys are cached)."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._jwks = jwt.PyJWKClient(f"https://{settings.auth0_domain}/.well-known/jwks.json", cache_keys=True, lifespan=3600)

    def verify(self, token: str, audiences: list[str] | None = None) -> Principal:
        try:
            key = self._jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=audiences or self._settings.auth0_audience,
                issuer=self._settings.auth0_issuer,
                leeway=30,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
        except jwt.PyJWTError as exc:
            raise _unauthorized("Invalid or expired token") from exc
        email = claims.get(self._settings.auth0_email_claim)
        return Principal(sub=claims["sub"], email=email.lower() if isinstance(email, str) else None)


async def get_principal(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
    x_dev_user: Annotated[str | None, Header()] = None,
) -> Principal:
    return await _principal(request, settings, authorization, x_dev_user, None)


async def get_reading_principal(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
    x_dev_user: Annotated[str | None, Header()] = None,
) -> Principal:
    """Like get_principal, also taking tokens issued for AUTH0_READING_AUDIENCES."""
    extra = [a.strip() for a in settings.auth0_reading_audiences.split(",") if a.strip()]
    return await _principal(request, settings, authorization, x_dev_user, [settings.auth0_audience, *extra])


async def _principal(request: Request, settings: Settings, authorization: str | None, x_dev_user: str | None,
                     audiences: list[str] | None) -> Principal:
    if settings.auth_mode == "dev":
        # Development only (config refuses this mode in production).
        email = (x_dev_user or settings.dev_user_email).strip().lower()
        if not email:
            raise _unauthorized("Dev mode: send X-Dev-User or set DEV_USER_EMAIL")
        principal = Principal(sub=f"dev|{email}", email=email)
    else:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise _unauthorized("Missing bearer token")
        verifier: TokenVerifier = request.app.state.verifier
        # PyJWKClient fetches keys over HTTP synchronously: keep it off the event loop.
        principal = await run_in_threadpool(verifier.verify, authorization.split(" ", 1)[1].strip(), audiences)

    check_allowed(principal, settings)
    return principal


def check_allowed(principal: Principal, settings: Settings) -> None:
    """ALLOWED_EMAILS / ALLOWED_SUBS: the Auth0 tenant is shared with Negentropix."""
    if not settings.allowlist_enabled:
        return
    if principal.email in settings.allowed_email_set or principal.sub in settings.allowed_sub_set:
        return
    # Tell the caller which identity was refused (their own email only), so a
    # wrong account and a missing email claim can be told apart from the app.
    provider = principal.sub.split("|")[0]
    if principal.email is None:
        log.warning("Forbidden: %s token has no email claim and its sub is not allowed", provider)
        detail = "Your sign-in didn't include a verified email, so eink can't check it."
    else:
        log.warning("Forbidden: %s user not in ALLOWED_EMAILS / ALLOWED_SUBS", provider)
        detail = f"{principal.email} isn't allowed to use eink."
    raise HTTPException(status.HTTP_403_FORBIDDEN, detail=detail)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
ReadingPrincipal = Annotated[Principal, Depends(get_reading_principal)]
