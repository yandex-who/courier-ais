from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from common.enums import Role
from common.security import TokenData, TokenError, decode_access_token


def make_auth(secret: str, algorithm: str = "HS256"):
    bearer = HTTPBearer(auto_error=False)

    def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> TokenData:
        if creds is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Требуется токен")
        try:
            return decode_access_token(creds.credentials, secret, algorithm)
        except TokenError:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Недействительный токен")

    def require_roles(*roles: Role):
        def dependency(user: TokenData = Depends(current_user)) -> TokenData:
            if user.role not in roles:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
            return user

        return dependency

    return current_user, require_roles
