from fastapi import APIRouter, Depends

from app.deps import get_current_user
from app.models import User
from app.schemas import UserRead

router = APIRouter(prefix="/users", tags=["Accounts"])


@router.get("/me", response_model=UserRead)
def my_profile(user: User = Depends(get_current_user)):
    return user
