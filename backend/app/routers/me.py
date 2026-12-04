from typing import Annotated

from fastapi import APIRouter, Depends

from ..auth import CurrentPrincipal
from ..config import Settings, get_settings

router = APIRouter(tags=["me"])


@router.get("/api/config")
async def public_config(settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """Public sign-in settings for the browser (none of these are secrets)."""
    return {
        "authMode": settings.auth_mode,
        "auth0Domain": settings.auth0_domain,
        "auth0ClientId": settings.auth0_client_id,
        "audience": settings.auth0_audience,
        # Whether Negentropix/MyLife can be connected (the "eink Connections" app is configured).
        "connectEnabled": settings.connect_enabled,
        **({"devUserEmail": settings.dev_user_email} if settings.auth_mode == "dev" else {}),
    }


@router.get("/api/me")
async def me(principal: CurrentPrincipal) -> dict:
    return {"sub": principal.sub, "email": principal.email}
