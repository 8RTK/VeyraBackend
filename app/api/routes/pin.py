from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import AuthSettings, CurrentUser, SessionDependency
from app.core.demo import DEMO_EMAIL
from app.core.errors import DomainError
from app.schemas.auth import TokenResponse
from app.schemas.pin import EnrollDevice, NewPin, PasswordProof, PinLogin, DeviceSecret, PinStatus
from app.services import pin


def pin_gate(request: Request, response: Response, session: SessionDependency, settings: AuthSettings) -> None:
    if settings.app_env != "development" and request.url.scheme != "https":
        raise DomainError(400, "https_required")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    pin.global_budget(session)


router = APIRouter(prefix="/auth/pin", tags=["Device PIN"], dependencies=[Depends(pin_gate)])


@router.post("/demo-device", response_model=DeviceSecret, status_code=201)
def enroll_demo(data: PasswordProof, user: CurrentUser, session: SessionDependency,
                settings: AuthSettings) -> DeviceSecret:
    if settings.app_env != "development" or user.email != DEMO_EMAIL:
        raise DomainError(403, "demo_only")
    return pin.enroll(session, user.id, "Veyra Demo", data.password.get_secret_value(), "1234")


@router.post("/devices", response_model=DeviceSecret, status_code=201)
def enroll(data: EnrollDevice, user: CurrentUser, session: SessionDependency) -> DeviceSecret:
    return pin.enroll(session, user.id, data.name, data.password.get_secret_value(), data.pin.get_secret_value())


@router.post("/login", response_model=TokenResponse, responses={
    400: {"description": "https_required outside development"},
    401: {"description": "pin_authentication_failed"},
    429: {"description": "pin_rate_limited"},
    503: {"description": "Authentication is not configured"},
})
def login(data: PinLogin, session: SessionDependency, settings: AuthSettings) -> TokenResponse:
    return pin.login(session, data.device_id, data.device_secret.get_secret_value(), data.pin.get_secret_value(), settings)


@router.get("/status", response_model=PinStatus)
def status(user: CurrentUser, session: SessionDependency) -> PinStatus:
    return pin.list_status(session, user)


@router.put("/devices/{device_id}/pin", response_model=DeviceSecret)
def change(device_id: UUID, data: NewPin, user: CurrentUser, session: SessionDependency) -> DeviceSecret:
    return pin.change_pin(session, user.id, device_id, data.password.get_secret_value(), data.pin.get_secret_value())


@router.delete("/devices/{device_id}", status_code=204)
def revoke(device_id: UUID, user: CurrentUser, session: SessionDependency) -> Response:
    pin.revoke(session, user.id, device_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/reset", status_code=204)
def reset(data: PasswordProof, user: CurrentUser, session: SessionDependency) -> Response:
    pin.reset(session, user.id, data.password.get_secret_value())
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
