from fastapi import APIRouter, HTTPException, Request, Response

from app.api.dependencies import AuthSettings, SessionDependency
from app.core.demo import DEMO_EMAIL, DEMO_LOGIN
from app.core.errors import DomainError
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest, TokenResponse, UserResponse
from app.services import auth_sessions
from app.services.auth import EmailAlreadyRegistered, authenticate_user, register_user

router = APIRouter(prefix="/auth", tags=["Authentication"])
TOKEN_HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache"}
HTTPS_ERROR = {400: {"description": "https_required outside development"}}
AUTH_UNAVAILABLE = {503: {"description": "Authentication is not configured"}}


@router.post("/register", response_model=UserResponse, status_code=201)
def register(credentials: RegisterRequest, session: SessionDependency) -> UserResponse:
    try:
        user = register_user(session, credentials)
    except EmailAlreadyRegistered:
        raise HTTPException(409, "Email already registered") from None
    return UserResponse.model_validate(user)


@router.post("/login", response_model=TokenResponse,
             responses={**AUTH_UNAVAILABLE, 401: {"description": "Invalid email or password"}})
def login(credentials: LoginRequest, session: SessionDependency, settings: AuthSettings,
          response: Response) -> TokenResponse:
    email = str(credentials.email)
    if email == DEMO_LOGIN:
        email = DEMO_EMAIL
    if email == DEMO_EMAIL and settings.app_env != "development":
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate": "Bearer"})
    user = authenticate_user(session, email, credentials.password.get_secret_value())
    if user is None:
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate": "Bearer"})
    response.headers.update(TOKEN_HEADERS)
    return auth_sessions.create(session, user, settings)


def require_secure_transport(request: Request, settings: AuthSettings) -> None:
    if settings.app_env != "development" and request.url.scheme != "https":
        raise DomainError(400, "https_required")


@router.post("/refresh", response_model=TokenResponse,
             responses={**HTTPS_ERROR, **AUTH_UNAVAILABLE,
                        401: {"description": "invalid_refresh_token"}})
def refresh(data: RefreshRequest, request: Request, response: Response,
            session: SessionDependency, settings: AuthSettings) -> TokenResponse:
    require_secure_transport(request, settings)
    response.headers.update(TOKEN_HEADERS)
    return auth_sessions.refresh(session, data.refresh_token.get_secret_value(), settings)


@router.post("/logout", status_code=204, responses={**HTTPS_ERROR, **AUTH_UNAVAILABLE})
def logout(data: RefreshRequest, request: Request, session: SessionDependency,
           settings: AuthSettings) -> Response:
    require_secure_transport(request, settings)
    auth_sessions.logout(session, data.refresh_token.get_secret_value())
    return Response(status_code=204, headers=TOKEN_HEADERS)
