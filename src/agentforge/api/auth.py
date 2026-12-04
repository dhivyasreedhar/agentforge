"""Caller auth for the `/v1/*` surface — a single static API key, not a
user/session system (see `docs/ARCHITECTURE.md` Section 8: no second caller existed
before the dashboard, so no auth existed either; a browsable dashboard is that
second caller, and a static bearer token is the minimal mechanism that closes the
gap without inventing a user database this project has no other need for).

Fails closed: an unconfigured `Settings.api_auth_token` means every guarded route
returns 503 ("auth not configured"), never a silent "no auth required" fallback —
the one behavior this module exists to guarantee.
"""

from __future__ import annotations

import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from agentforge.core.config import Settings, get_settings

_bearer_scheme = HTTPBearer(auto_error=False)


def require_api_key(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> None:
    if settings.api_auth_token is None:
        raise HTTPException(status_code=503, detail="API auth is not configured")
    # Constant-time compare — a plain `!=` leaks timing information proportional
    # to the matching prefix length, letting a network attacker recover the
    # token byte-by-byte.
    if credentials is None or not secrets.compare_digest(
        credentials.credentials, settings.api_auth_token.get_secret_value()
    ):
        raise HTTPException(status_code=401, detail="invalid or missing API credentials")
