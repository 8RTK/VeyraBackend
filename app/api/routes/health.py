from fastapi import APIRouter, HTTPException, Request, status

from app.schemas.health import DatabaseHealthResponse, HealthResponse
from app.services.health import database_available

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse()


@router.get("/health/db", response_model=DatabaseHealthResponse,
            responses={503: {"description": "PostgreSQL unavailable"}})
def database_health(request: Request) -> DatabaseHealthResponse:
    if not database_available(request.app.state.db_engine):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )
    return DatabaseHealthResponse()
