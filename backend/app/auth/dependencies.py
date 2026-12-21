from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from app.auth.jwt import decode_access_token
from app.db.models import User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error = False)


async def get_user_from_token(token: str, db: AsyncSession) -> User | None:
    user_id = decode_access_token(token)
    
    if not user_id:
        return None
    
    return await db.get(User, user_id)


async def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), db: AsyncSession = Depends(get_db)) -> User:

    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code = status.HTTP_401_UNAUTHORIZED, detail = "Missing or invalid bearer token")
    
    user = await get_user_from_token(credentials.credentials, db)

    if not user:
        raise HTTPException(status_code = status.HTTP_401_UNAUTHORIZED, detail = "Invalid or expired token")
    
    return user
