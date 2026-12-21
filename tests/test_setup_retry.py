"""Regression tests for transient cloud failures during entry setup (#22)."""

from unittest.mock import AsyncMock

import aiohttp
import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from custom_components.mystiebel import _fetch_installations


@pytest.mark.parametrize("stage", ["authenticate", "get_installations"])
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (aiohttp.ClientConnectionError("DNS unavailable"), ConfigEntryNotReady),
        (aiohttp.ClientPayloadError("Incomplete response"), ConfigEntryNotReady),
        (TimeoutError(), ConfigEntryNotReady),
        (aiohttp.ClientResponseError(None, (), status=408), ConfigEntryNotReady),
        (aiohttp.ClientResponseError(None, (), status=429), ConfigEntryNotReady),
        (aiohttp.ClientResponseError(None, (), status=500), ConfigEntryNotReady),
        (aiohttp.ClientResponseError(None, (), status=503), ConfigEntryNotReady),
        (aiohttp.ClientResponseError(None, (), status=401), ConfigEntryAuthFailed),
        (aiohttp.ClientResponseError(None, (), status=403), ConfigEntryAuthFailed),
        (
            aiohttp.ClientResponseError(None, (), status=400),
            aiohttp.ClientResponseError,
        ),
        (ValueError("No token"), ValueError),
    ],
)
async def test_setup_errors(stage, error, expected):
    auth = AsyncMock()
    getattr(auth, stage).side_effect = error
    with pytest.raises(expected) as raised:
        await _fetch_installations(auth)
    if expected in (ConfigEntryNotReady, ConfigEntryAuthFailed):
        assert raised.value.__cause__ is error
    else:
        assert raised.value is error
    if stage == "authenticate":
        auth.get_installations.assert_not_awaited()


async def test_recover_after_dns_failure():
    auth = AsyncMock()
    auth.authenticate.side_effect = [
        aiohttp.ClientConnectionError("DNS unavailable"),
        None,
    ]
    auth.get_installations.return_value = {"items": [{"id": "1"}]}
    with pytest.raises(ConfigEntryNotReady):
        await _fetch_installations(auth)
    assert await _fetch_installations(auth) == {"items": [{"id": "1"}]}
    assert auth.authenticate.await_count == 2
    auth.get_installations.assert_awaited_once_with()
