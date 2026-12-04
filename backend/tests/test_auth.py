"""Token verification with a locally generated key (no network, no Auth0 account needed)."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from pydantic import ValidationError

from app.auth import Principal, TokenVerifier, check_allowed
from app.config import Settings

DOMAIN = "auth.example.com"
AUDIENCE = "https://eink.negentropix.app"
EMAIL_CLAIM = "https://negentropix.app/email"


@pytest.fixture
def keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, private.public_key()


@pytest.fixture
def verifier(keys, monkeypatch):
    settings = Settings(environment="test", auth_mode="auth0", auth0_domain=DOMAIN)
    v = TokenVerifier(settings)

    class Key:
        key = keys[1]

    monkeypatch.setattr(v._jwks, "get_signing_key_from_jwt", lambda token: Key())
    return v


def make_token(private, **overrides):
    now = int(time.time())
    claims = {"sub": "auth0|abc", "iss": f"https://{DOMAIN}/", "aud": AUDIENCE, "iat": now, "exp": now + 600, EMAIL_CLAIM: "Me@Example.com"}
    claims.update(overrides)
    return jwt.encode(claims, private, algorithm="RS256")


def test_valid_token(keys, verifier):
    p = verifier.verify(make_token(keys[0]))
    assert p.sub == "auth0|abc"
    assert p.email == "me@example.com"


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "https://api.negentropix.app"},  # a Negentropix token must not work here
        {"iss": "https://evil.example.com/"},
        {"exp": int(time.time()) - 3600},
    ],
)
def test_rejected_tokens(keys, verifier, overrides):
    with pytest.raises(HTTPException) as err:
        verifier.verify(make_token(keys[0], **overrides))
    assert err.value.status_code == 401


def test_production_requires_auth0_and_allowlist():
    with pytest.raises(ValidationError):
        Settings(environment="production", auth_mode="dev", allowed_emails="me@example.com")
    with pytest.raises(ValidationError):
        Settings(environment="production", auth_mode="auth0", auth0_domain=DOMAIN, allowed_emails="")
    s = Settings(environment="production", auth_mode="auth0", auth0_domain=DOMAIN, allowed_emails=" Me@Example.com , ", token_key="k")
    assert s.allowed_email_set == {"me@example.com"}
    s = Settings(environment="production", auth_mode="auth0", auth0_domain=DOMAIN, allowed_subs="auth0|abc, ", token_key="k")
    assert s.allowed_sub_set == {"auth0|abc"}


def test_allowlist_by_email_or_sub():
    s = Settings(environment="test", auth_mode="auth0", auth0_domain=DOMAIN, allowed_emails="me@example.com", allowed_subs="auth0|me")
    check_allowed(Principal(sub="auth0|other", email="me@example.com"), s)  # by email
    check_allowed(Principal(sub="auth0|me", email=None), s)  # by sub, no email claim
    with pytest.raises(HTTPException) as err:
        check_allowed(Principal(sub="auth0|x", email=None), s)
    assert err.value.status_code == 403 and "didn't include a verified email" in err.value.detail
    with pytest.raises(HTTPException) as err:
        check_allowed(Principal(sub="auth0|x", email="x@example.com"), s)
    assert err.value.detail == "x@example.com isn't allowed to use eink."
