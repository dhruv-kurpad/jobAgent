from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        errors: dict[str, list[str]] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.errors = errors
        super().__init__(detail)


class UnauthorizedError(AppError):
    def __init__(self, detail: str = "Missing or invalid API key") -> None:
        super().__init__(status.HTTP_401_UNAUTHORIZED, "unauthorized", detail)


class NotFoundError(AppError):
    def __init__(self, detail: str = "Not found") -> None:
        super().__init__(status.HTTP_404_NOT_FOUND, "not_found", detail)


class ValidationAppError(AppError):
    def __init__(
        self,
        detail: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        errors: dict[str, list[str]] | None = None,
    ) -> None:
        super().__init__(status_code, "validation_error", detail, errors)


class ConflictError(AppError):
    def __init__(self, detail: str = "Conflict") -> None:
        super().__init__(status.HTTP_409_CONFLICT, "conflict", detail)


class PreconditionFailedError(AppError):
    def __init__(self, detail: str = "Precondition failed") -> None:
        super().__init__(status.HTTP_412_PRECONDITION_FAILED, "precondition_failed", detail)


class UpstreamError(AppError):
    def __init__(self, detail: str = "Upstream service error") -> None:
        super().__init__(status.HTTP_502_BAD_GATEWAY, "upstream_error", detail)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        body: dict[str, object] = {"detail": exc.detail, "code": exc.code}
        if exc.errors is not None:
            body["errors"] = exc.errors
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors: dict[str, list[str]] = {}
        for err in exc.errors():
            field = ".".join(str(p) for p in err["loc"])
            errors.setdefault(field, []).append(err["msg"])
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "Validation failed", "code": "validation_error", "errors": errors},
        )
