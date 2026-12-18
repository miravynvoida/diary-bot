from fastapi import HTTPException

# Коды системных ошибок
class ErrorCode:
    ERR_DB_TIMEOUT = "ERR_DB_TIMEOUT"
    ERR_DB_CORRUPTED = "ERR_DB_CORRUPTED"
    ERR_AUTH_NO_TOKEN = "ERR_AUTH_NO_TOKEN"
    ERR_AUTH_INVALID_HASH = "ERR_AUTH_INVALID_HASH"
    ERR_AUTH_USER_NOT_FOUND = "ERR_AUTH_USER_NOT_FOUND"
    ERR_AUTH_FORBIDDEN = "ERR_AUTH_FORBIDDEN"
    ERR_AUTH_MAX_NOT_LINKED = "ERR_AUTH_MAX_NOT_LINKED"
    ERR_AUTH_DISABLED = "ERR_AUTH_DISABLED"
    ERR_RATE_LIMIT = "ERR_RATE_LIMIT"
    ERR_FORBIDDEN_ROLE = "ERR_FORBIDDEN_ROLE"
    ERR_MAINTENANCE_ACTIVE = "ERR_MAINTENANCE_ACTIVE"
    ERR_LESSON_DUPLICATE = "ERR_LESSON_DUPLICATE"
    ERR_FILE_PARSE_FAILED = "ERR_FILE_PARSE_FAILED"
    ERR_INTERNAL_PANIC = "ERR_INTERNAL_PANIC"

class AppError(HTTPException):
    def __init__(self, code: str, detail: str, status_code: int = 400):
        super().__init__(
            status_code=status_code,
            detail={"error_code": code, "message": detail}
        )