from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials

from ... import __version__
from ..dependencies import bearer_scheme, check_api_key
from ..schemas import HealthResponse, VersionResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> HealthResponse:
    if not request.app.state.config.security.public_health:
        check_api_key(request, credentials)
    return HealthResponse(status="ok")


@router.get("/version", response_model=VersionResponse)
async def version() -> VersionResponse:
    """Application version (public: it is also in the public OpenAPI schema)."""
    return VersionResponse(name="browser-relay", version=__version__)
