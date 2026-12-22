from fastapi import APIRouter, Response

from app.core.deps import CurrentUser, Db
from app.modules.auth import service
from app.modules.auth.schemas import MeOut, PasswordIn, ProfileIn

router = APIRouter(prefix="/me", tags=["auth"])


@router.patch("")
async def update_profile(data: ProfileIn, ctx: CurrentUser, db: Db) -> MeOut:
    return await service.update_profile(db, ctx, data)


@router.post("/password", status_code=204)
async def change_password(data: PasswordIn, ctx: CurrentUser, db: Db) -> Response:
    await service.change_password(db, ctx, data)
    return Response(status_code=204)
