from typing import Annotated

from fastapi import APIRouter, Query, status

from app.dependencies import Ctx, Db, ManageUsers, ReadUsers
from app.features.users import service
from app.features.users.schemas import (
    PasswordResetOut,
    UserCreate,
    UserCreated,
    UserOut,
    UserUpdate,
)
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=Page[UserOut])
def list_users(
    db: Db,
    p: ReadUsers,
    params: Pagination,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: Annotated[str | None, Query(max_length=64)] = None,
    pbs_id: int | None = None,
    is_active: bool | None = None,
) -> Page[UserOut]:
    items, total = service.list_users(
        db,
        p,
        params,
        q=q,
        role=role,
        pbs_id=pbs_id,
        is_active=is_active,
    )
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Db, p: ReadUsers) -> UserOut:
    return service.get_user(db, p, user_id)


@router.post("", response_model=UserCreated, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, db: Db, ctx: Ctx, p: ManageUsers) -> UserCreated:
    user, password = service.create_user(db, ctx, p, body)
    return UserCreated(**user.model_dump(), temporary_password=password)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, db: Db, ctx: Ctx, p: ManageUsers) -> UserOut:
    return service.update_user(db, ctx, p, user_id, body)


@router.post("/{user_id}/unlock", response_model=UserOut)
def unlock_user(user_id: int, db: Db, ctx: Ctx, p: ManageUsers) -> UserOut:
    return service.unlock_user(db, ctx, p, user_id)


@router.post("/{user_id}/reset-password", response_model=PasswordResetOut)
def reset_password(user_id: int, db: Db, ctx: Ctx, p: ManageUsers) -> PasswordResetOut:
    password = service.reset_password(db, ctx, p, user_id)
    return PasswordResetOut(user_id=user_id, temporary_password=password)
