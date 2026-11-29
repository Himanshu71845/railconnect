import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlmodel import Session, select

from app.config import get_settings
from app.database import engine, init_db
from app.models import User
from app.routers import admin, auth, bookings, trains, users
from app.security import hash_password

log = logging.getLogger("railconnect")


def seed_admin() -> None:
    """Create the first administrator from ADMIN_EMAIL / ADMIN_PASSWORD (if set)."""
    settings = get_settings()
    if not settings.admin_email or not settings.admin_password:
        return
    if "REPLACE_ME" in settings.admin_password:
        log.warning("ADMIN_PASSWORD is still the placeholder; admin account not created")
        return
    email = settings.admin_email.strip().lower()
    with Session(engine) as session:
        if session.exec(select(User).where(User.email == email)).first() is None:
            session.add(
                User(
                    name=settings.admin_name,
                    email=email,
                    hashed_password=hash_password(settings.admin_password),
                    is_admin=True,
                )
            )
            session.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_admin()
    yield


app = FastAPI(
    title="RailConnect API",
    version="1.0.0",
    description="Mini railway booking backend: accounts, admin control, train search and ticket booking.",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(admin.router)
app.include_router(trains.router)
app.include_router(bookings.router)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    """Readable validation errors. Inputs are not echoed back, so passwords never leak into responses."""
    errors = []
    for err in exc.errors():
        location = [str(p) for p in err["loc"] if p not in ("body", "query", "path")]
        message = err["msg"].removeprefix("Value error, ")
        errors.append({"field": ".".join(location) or "request", "message": message})
    return JSONResponse(status_code=422, content={"detail": "Validation failed", "errors": errors})


@app.get("/", tags=["Health"])
def root():
    return {"service": "RailConnect API", "docs": "/docs"}


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok"}
