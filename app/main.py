from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.routes import accounts, auth, demo, health, users, fx, pin, transactions
from app.core.errors import DomainError
from app.services.rates import RatesUnavailable
from app.core.config import Settings
from app.db.session import create_db_engine, create_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_db_engine(config)
        application.state.db_engine = engine
        application.state.session_factory = create_session_factory(engine)
        try:
            yield
        finally:
            engine.dispose()

    application = FastAPI(title="Veyra Backend", version="0.1.0", lifespan=lifespan)
    application.state.settings = config

    @application.exception_handler(DomainError)
    async def exchange_error(request: Request, error: DomainError) -> JSONResponse:
        return JSONResponse(status_code=error.status, content={"detail": error.code},
                            headers={"Cache-Control": "no-store", **({"Retry-After": "60"} if error.status == 429 else {})})

    @application.exception_handler(RatesUnavailable)
    async def rates_error(request: Request, error: RatesUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "rates_unavailable"})

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, error: RequestValidationError) -> JSONResponse:
        # Never echo passwords or tokens supplied in invalid requests.
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]})

    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(users.router)
    application.include_router(accounts.router)
    application.include_router(fx.router)
    application.include_router(pin.router)
    application.include_router(transactions.router)
    if config.app_env == "development":
        application.include_router(demo.router)
    return application


app = create_app()
