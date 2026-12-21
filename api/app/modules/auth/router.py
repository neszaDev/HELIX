from fastapi import APIRouter, Request, Response

from app.core.deps import CurrentUser, Db
from app.core.errors import ApiError
from app.core.security import clear_session_cookies, set_session_cookies
from app.modules.auth import service
from app.modules.auth.models import User
from app.modules.auth.schemas import LoginIn, MeOut, RegisterIn

router = APIRouter(prefix="/auth", tags=["auth"])


async def _signed_in(request: Request, response: Response, db: Db, user: User) -> MeOut:
    settings = request.app.state.settings
    token, csrf = await service.start_session(db, user, settings.session_secret.get_secret_value())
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


@router.post("/logout", status_code=204)
async def logout(ctx: CurrentUser, request: Request, db: Db) -> Response:
    await service.end_session(db, ctx.session_id)
    response = Response(status_code=204)
    clear_session_cookies(response, request.app.state.settings.cookie_secure)
    return response


@router.get("/me")
async def me(ctx: CurrentUser, db: Db) -> MeOut:
    return await service.me(db, ctx.user_id)
