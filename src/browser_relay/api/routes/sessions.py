from fastapi import APIRouter, Depends, Response

from ...sessions.manager import SessionManager
from ...sessions.models import SessionCreate, SessionRecord
from ..dependencies import get_sessions, require_api_key
from ..schemas import SessionResponse

router = APIRouter(prefix="/sessions", tags=["sessions"], dependencies=[Depends(require_api_key)])


def _response(manager: SessionManager, record: SessionRecord) -> SessionResponse:
    return SessionResponse.from_record(record, running=manager.is_running(record.id))


@router.post("", status_code=201, response_model=SessionResponse)
async def create_session(
    body: SessionCreate, manager: SessionManager = Depends(get_sessions)
) -> SessionResponse:
    return _response(manager, await manager.create(body))


@router.get("", response_model=list[SessionResponse])
async def list_sessions(manager: SessionManager = Depends(get_sessions)) -> list[SessionResponse]:
    return [_response(manager, r) for r in manager.list()]


@router.get("/{session_id}", response_model=SessionResponse)
async def get_session(
    session_id: str, manager: SessionManager = Depends(get_sessions)
) -> SessionResponse:
    return _response(manager, manager.get(session_id))


@router.post("/{session_id}/start", response_model=SessionResponse)
async def start_session(
    session_id: str, manager: SessionManager = Depends(get_sessions)
) -> SessionResponse:
    return _response(manager, await manager.start(session_id))


@router.post("/{session_id}/authenticate", response_model=SessionResponse)
async def authenticate_session(
    session_id: str, manager: SessionManager = Depends(get_sessions)
) -> SessionResponse:
    """Start the browser if needed and open the session origin for a human to log in."""
    return _response(manager, await manager.authenticate(session_id))


@router.post("/{session_id}/check", response_model=SessionResponse)
async def check_session(
    session_id: str, manager: SessionManager = Depends(get_sessions)
) -> SessionResponse:
    return _response(manager, await manager.check(session_id))


@router.post("/{session_id}/stop", response_model=SessionResponse)
async def stop_session(
    session_id: str, manager: SessionManager = Depends(get_sessions)
) -> SessionResponse:
    """Close the browser but keep the session registered."""
    return _response(manager, await manager.stop(session_id))


@router.delete("/{session_id}", status_code=204)
async def delete_session(
    session_id: str,
    purge_profile: bool = False,
    manager: SessionManager = Depends(get_sessions),
) -> Response:
    """Stop and unregister the session. The browser profile is kept unless purged."""
    await manager.delete(session_id, purge_profile=purge_profile)
    return Response(status_code=204)

