from fastapi import HTTPException


def api_error(http_status: int, code: str, message: str, **extra) -> HTTPException:
    """Errors carry a stable machine code so the frontend can show a translated message."""
    return HTTPException(status_code=http_status, detail={"code": code, "message": message, **extra})


def not_found(what: str = "resource") -> HTTPException:
    return api_error(404, "not_found", f"{what} not found")
