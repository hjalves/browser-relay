from fastapi import APIRouter, Depends

from ...requests.executor import RequestExecutor
from ...requests.models import ExecuteRequest, ExecuteResponse
from ..dependencies import get_executor, require_api_key

router = APIRouter(prefix="/sessions", tags=["requests"], dependencies=[Depends(require_api_key)])


@router.post("/{session_id}/requests", response_model=ExecuteResponse)
async def execute_request(
    session_id: str,
    body: ExecuteRequest,
    executor: RequestExecutor = Depends(get_executor),
) -> ExecuteResponse:
    """Execute an HTTP request through the session's browser.

    The upstream status is returned in the response body; upstream HTTP errors
    do not change the status of this response.
    """
    return await executor.execute(session_id, body)
