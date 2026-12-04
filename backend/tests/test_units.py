"""Checks that need no database."""

import asyncio

import pytest

from app.config import Settings
from app.connectors import ConnectorError, check_target, join_url, select


def test_join_url():
    assert join_url("https://a.b/api", "/x") == "https://a.b/api/x"
    for bad in ("x", "//evil.com/", "https://evil.com/"):
        with pytest.raises(ConnectorError):
            join_url("https://a.b", bad)


def test_select():
    data = {"items": [{"t": "a"}, {"t": "b"}], "a/b": 1}
    assert select(data, "") is data
    assert select(data, "/items/1/t") == "b"
    assert select(data, "/a~1b") == 1
    for bad in ("/items/5", "/nope", "/items/0/t/x", "items"):
        with pytest.raises(ConnectorError):
            select(data, bad)


def _settings(**kw):
    return Settings(_env_file=None, auth_mode="dev", **kw)


@pytest.mark.parametrize("url", ["http://example.com/", "https://127.0.0.1/", "https://localhost/", "https://10.0.0.5/", "https://169.254.169.254/"])
def test_check_target_refuses_private_and_plain_http(url):
    with pytest.raises(ConnectorError):
        asyncio.run(check_target(url, _settings()))


def test_check_target_allows_private_in_dev():
    asyncio.run(check_target("http://localhost:8000/", _settings(allow_private_targets=True)))


def test_production_requires_allowlist_and_key():
    with pytest.raises(ValueError):
        Settings(_env_file=None, environment="production", auth_mode="auth0", auth0_domain="d", token_key="k")
    with pytest.raises(ValueError):
        Settings(_env_file=None, environment="production", auth_mode="auth0", auth0_domain="d", allowed_emails="a@b.c")
