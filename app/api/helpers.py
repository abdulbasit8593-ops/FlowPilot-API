"""Response envelope helpers - every endpoint answers
200 {"success": true, ...} or 4xx/5xx {"success": false, "error": "<msg>"}.
Never raise HTTPException for engine failures (its {"detail"} body would
break the envelope).
"""
from fastapi.responses import JSONResponse

from app.logger import plain_error


def ok(**extras) -> JSONResponse:
    return JSONResponse(status_code=200, content={"success": True, **extras})


def fail(error: str, status: int = 500, **extras) -> JSONResponse:
    return JSONResponse(status_code=status, content={"success": False, "error": plain_error(error) if isinstance(error, str) else error, **{k: v for k, v in extras.items() if v is not None}})
