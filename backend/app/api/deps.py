"""
Shared dependency aliases for the API routes.

Use them as parameter annotations, e.g. `def route(db: DbSession, current_user: CurrentUser)`.
Auth is added per route, not per router: `POST /users`, `POST /token` and the sync status are public.
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.utils.security import get_current_user

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
