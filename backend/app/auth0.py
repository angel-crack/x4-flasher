"""Auth0 code flow (with PKCE) for connecting the person's other apps.

Sign-in to this site is the "eink Web" SPA (see auth.py). Connecting Negentropix
or MyLife uses a separate confidential app, "eink Connections": we ask for an
access token for that API's audience plus `offline_access`, keep the refresh
token (encrypted) and refresh it whenever a reader needs fresh data, so the
calls run as that person even when no browser is open.
"""

import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode

import httpx
import jwt

from .config import Settings


class Auth0Error(Exception):
    pass


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class Auth0Client:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self._s = settings
        self._http = http
        self._base = f"https://{settings.auth0_domain}"
        self._jwks: dict | None = None
        self._jwks_at = 0.0

    @property
    def issuer(self) -> str:
        return self._base + "/"

    def authorize_url(self, *, state: str, challenge: str, nonce: str, scope: str, audience: str | None = None,
                      prompt: str | None = None) -> str:
        q = {
            "response_type": "code",
            "client_id": self._s.auth0_connect_client_id,
            "redirect_uri": self._s.connect_callback_url,
            "scope": scope,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if audience:
            q["audience"] = audience
        if prompt:
            q["prompt"] = prompt
        return f"{self._base}/authorize?{urlencode(q)}"

    async def _token(self, form: dict) -> dict:
        form = {"client_id": self._s.auth0_connect_client_id, "client_secret": self._s.auth0_connect_client_secret, **form}
        try:
            r = await self._http.post(f"{self._base}/oauth/token", data=form, timeout=10)
        except httpx.HTTPError as exc:
            raise Auth0Error(f"Auth0 unreachable ({exc.__class__.__name__})") from exc
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200:
            raise Auth0Error(body.get("error_description") or body.get("error") or f"HTTP {r.status_code}")
        return body

    async def exchange_code(self, code: str, verifier: str) -> dict:
        return await self._token({
            "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
            "redirect_uri": self._s.connect_callback_url,
        })

    async def refresh(self, refresh_token: str) -> dict:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def _signing_key(self, kid: str):
        if self._jwks is None or time.time() - self._jwks_at > 3600 or not any(k.get("kid") == kid for k in self._jwks["keys"]):
            r = await self._http.get(f"{self._base}/.well-known/jwks.json", timeout=10)
            r.raise_for_status()
            self._jwks, self._jwks_at = r.json(), time.time()
        for k in self._jwks["keys"]:
            if k.get("kid") == kid:
                return jwt.PyJWK(k).key
        raise Auth0Error("Unknown signing key")

    async def verify_id_token(self, id_token: str, nonce: str) -> dict:
        try:
            kid = jwt.get_unverified_header(id_token).get("kid", "")
            claims = jwt.decode(
                id_token, await self._signing_key(kid), algorithms=["RS256"],
                audience=self._s.auth0_connect_client_id, issuer=self.issuer, leeway=30,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
        except (jwt.PyJWTError, httpx.HTTPError) as exc:
            raise Auth0Error(f"Invalid ID token ({exc.__class__.__name__})") from exc
        if claims.get("nonce") != nonce:
            raise Auth0Error("Invalid ID token (nonce)")
        return claims
