from datetime import timedelta

from fastapi import APIRouter, Request, Response

from app.cli.seed import seed_demo
from app.core.deps import CurrentUser, Db
from app.core.errors import ApiError
from app.core.ratelimit import hit
from app.core.security import SESSION_COOKIE, clear_session_cookies, set_session_cookies
from app.modules.auth import service
from app.modules.auth.models import User
from app.modules.auth.schemas import DemoIn, LoginIn, MeOut, RegisterIn

router = APIRouter(prefix="/auth", tags=["auth"])
# Global cap: demo sign-in needs no credentials, so bound how fast anyone can mint sessions.
DEMO_LIMIT = 60
DEMO_WINDOW = timedelta(minutes=1)


async def _signed_in(request: Request, response: Response, db: Db, user: User) -> MeOut:
    settings = request.app.state.settings
    token, csrf = await service.start_session(
        db, user, settings.session_secret.get_secret_value(), request.cookies.get(SESSION_COOKIE)
    )
    set_session_cookies(response, token, csrf, settings.cookie_secure)
    return await service.me(db, user.id)


@router.post("/register", status_code=201)
async def register(data: RegisterIn, request: Request, response: Response, db: Db) -> MeOut:
    if not request.app.state.settings.registration_enabled:
        raise ApiError(403, "registration_disabled", "Registration is turned off.")
    user = await service.register(db, data)
    return await _signed_in(request, response, db, user)


@router.post("/login")
async def login(data: LoginIn, request: Request, response: Response, db: Db) -> MeOut:
    user = await service.authenticate(db, data)
    return await _signed_in(request, response, db, user)


@router.post("/demo")
async def demo(data: DemoIn, request: Request, response: Response, db: Db) -> MeOut:
    if not request.app.state.settings.demo_mode:
        raise ApiError(404, "not_found")
    await hit(db, "demo:global", DEMO_WINDOW, DEMO_LIMIT)
    seeded = await seed_demo(db)
    user = seeded.admin if data.role == "ADMIN" else seeded.agent
    return await _signed_in(request, response, db, user)


@router.post("/logout", status_code=204)
async def logout(ctx: CurrentUser, request: Request, db: Db) -> Response:
    await service.end_session(db, ctx.session_id)
    response = Response(status_code=204)
    clear_session_cookies(response, request.app.state.settings.cookie_secure)
    return response


@router.get("/me")
async def me(ctx: CurrentUser, db: Db) -> MeOut:
    return await service.me(db, ctx.user_id)
