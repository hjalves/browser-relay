"""Public entry points that tell clients where things are."""

from fastapi import APIRouter

from ..schemas import IndexResponse

API_PREFIX = "/api/v1"

router = APIRouter(tags=["index"])

INDEX = IndexResponse(
    name="BrowserRelay",
    api=API_PREFIX,
    docs="/docs",
    health=f"{API_PREFIX}/health",
)


@router.get("/", response_model=IndexResponse)
async def root() -> IndexResponse:
    """Service index (no API key needed)."""
    return INDEX


@router.get(API_PREFIX, response_model=IndexResponse)
async def api_root() -> IndexResponse:
    """API index (no API key needed)."""
    return INDEX
