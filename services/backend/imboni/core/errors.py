"""One error shape for the whole API: {"error": {"code", "message"}}."""

import logging

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from imboni.core.logs import reference

log = logging.getLogger("imboni")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


# Raised by functions and triggers in supabase/migrations.
DATABASE_ERRORS = {
    "IM001": AppError(409, "last_owner", "A workspace needs at least one active owner."),
    "IM002": AppError(403, "email_not_confirmed", "Confirm your email address first."),
    "IM003": AppError(
        404,
        "invitation_invalid",
        "This invitation is not valid for your account. It may have expired, been withdrawn, "
        "or been sent to a different email address.",
    ),
    "IM004": AppError(409, "already_member", "You already belong to this workspace."),
    "IM005": AppError(409, "user_limit_reached", "This workspace has reached its user limit."),
    "IM006": AppError(403, "registrations_closed", "New companies can't be registered right now."),
    "IM007": AppError(
        409, "billing_not_ready", "Imboni can't write invoices yet. Its billing isn't set up."
    ),
    "IM008": AppError(409, "not_available", "This isn't available for this subscription."),
    "IM009": AppError(409, "invoice_unpaid", "Pay the open invoice first."),
    "IM010": AppError(409, "billing_details_missing", "The company's billing details are missing."),
    "IM011": AppError(409, "same_plan", "The company is on this plan already."),
    "IM012": AppError(409, "invoice_not_open", "This invoice isn't open any more."),
    "IM013": AppError(403, "no_support_access", "The company hasn't allowed this, or it ended."),
    "IM014": AppError(409, "subscription_needed", "Give the company a subscription first."),
    # Composite foreign keys include the tenant, so another company's id lands here too.
    "23503": AppError(
        422, "invalid_reference", "That refers to something that isn't in this company."
    ),
}


# Nothing was saved, and trying again helps. Every other database error is a mistake of ours.
_BUSY = {"55P03", "57014", "40P01", "40001", "53300", "25P03"}


def _response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _note(request: Request, exc: Exception) -> None:
    """For the health page: what failed and where, never what the error said."""
    if monitor := getattr(request.app.state, "monitor", None):
        place = f"{request.method} {getattr(request.scope.get('route'), 'path', '')}"
        monitor.failed(place, type(exc).__name__, reference.get())


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return _response(exc.status, exc.code, exc.message)

    @app.exception_handler(psycopg.Error)
    async def database_error(request: Request, exc: psycopg.Error) -> JSONResponse:
        known = DATABASE_ERRORS.get(exc.sqlstate or "")
        if known:
            return _response(known.status, known.code, known.message)
        _note(request, exc)
        # Without a code, the database wasn't reached at all.
        if exc.sqlstate in _BUSY or (exc.sqlstate is None and isinstance(exc, OperationalError)):
            log.warning("database busy or away", exc_info=exc)
            answer = _response(503, "busy", "Imboni is very busy. Nothing was saved. Try again.")
            answer.headers["Retry-After"] = "5"
            return answer
        log.error("database error", exc_info=exc)
        return _response(500, "internal_error", "Something went wrong. Nothing was saved.")

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0]
        field = ".".join(str(part) for part in first["loc"][1:])
        message = first["msg"].removeprefix("Value error, ")
        return _response(422, "invalid_request", f"{field}: {message}" if field else message)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return _response(exc.status_code, "http_error", str(exc.detail))
