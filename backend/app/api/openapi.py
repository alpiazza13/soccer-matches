"""The OpenAPI schema's error bodies (#47).

Every error this API sends on purpose is `{"detail": "<message>"}` (`ErrorDetail`): an
`HTTPException`, and a 422 too, because `main.py`'s `RequestValidationError` handler replaces
FastAPI's default list of errors with one message. FastAPI still documents its default 422 body
(`HTTPValidationError`) on every route with parameters, and the frontend's types are generated from
this schema (`npm run gen:api`), so the schema is corrected once here, for every route, current
and future:

- every 422 points to `ErrorDetail`, and FastAPI's `HTTPValidationError` and `ValidationError`
  schemas are removed;
- every route with a bearer security requirement (it depends on `get_current_user`) gets a 401
  with `ErrorDetail`, unless it documents its own.

Other statuses are declared on the routes themselves (`responses=`).
"""

from typing import Any

from fastapi import FastAPI

from app.schemas import ErrorDetail

ERROR_DETAIL_REF = {"$ref": "#/components/schemas/ErrorDetail"}
FASTAPI_VALIDATION_SCHEMAS = ("HTTPValidationError", "ValidationError")


def _json_body(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {"application/json": {"schema": dict(ERROR_DETAIL_REF)}},
    }


def document_error_bodies(schema: dict[str, Any]) -> None:
    """Correct the error bodies in a FastAPI OpenAPI schema, in place (see the module docstring)."""
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            responses = operation.setdefault("responses", {})
            if "422" in responses:
                responses["422"] = _json_body(
                    responses["422"].get("description", "Validation Error")
                )
            if operation.get("security"):
                responses.setdefault("401", _json_body("Missing, invalid or expired bearer token"))

    schemas = schema.setdefault("components", {}).setdefault("schemas", {})
    for name in FASTAPI_VALIDATION_SCHEMAS:
        schemas.pop(name, None)
    schemas.setdefault("ErrorDetail", ErrorDetail.model_json_schema())


class ErrorBodiesFastAPI(FastAPI):
    """FastAPI whose `/openapi.json` (and `/docs`) documents the error bodies the API really sends."""

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is None:
            # FastAPI builds the schema and caches it in self.openapi_schema; corrected once here.
            document_error_bodies(super().openapi())
        return super().openapi()  # the cached, corrected schema
