from contextlib import asynccontextmanager

from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mangum import Mangum

from app.api.openapi import ErrorBodiesFastAPI
from app.api.routes import matches, sync, users
from app.config import get_settings
from app.logging_config import configure_logging

configure_logging()


@asynccontextmanager
async def lifespan(app):
    yield


# ErrorBodiesFastAPI: /openapi.json documents every error body as {"detail": str}, the 422 from
# validation_exception_handler below included (app/api/openapi.py, #47).
app = ErrorBodiesFastAPI(
    title="Soccer Match Tracker API",
    description="API for tracking soccer matches and highlights",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Preflight (OPTIONS) requests are answered by CORSMiddleware above, before routing.


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Soccer Match Tracker API",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}


# Routes by area: app/api/routes/{users,matches,sync}.py. Auth is per route (see app/api/deps.py).
app.include_router(users.router)
app.include_router(matches.router)
app.include_router(sync.router)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    """
    Overrides the default 422 error response to provide a
    cleaner message for the frontend.
    """
    errors = exc.errors()
    if not errors:
        return JSONResponse(status_code=422, content={"detail": "Validation error"})

    # Grab the first error in the list
    first_error = errors[0]

    # field name is usually the last item in the 'loc' tuple (e.g., 'email' or 'password')
    field = str(first_error.get("loc", ["field"])[-1])
    msg = first_error.get("msg", "Invalid value")

    # Simplify common Pydantic messages
    if "value is not a valid email address" in msg:
        clean_message = "Please enter a valid email address."
    else:
        clean_message = f"Invalid {field}: {msg}"

    return JSONResponse(
        status_code=422,
        content={"detail": clean_message},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)

# The API Lambda's handler. lifespan="off": the app's lifespan does nothing, and Mangum would
# otherwise run it, and log five INFO lines about it, on every request.
handler = Mangum(app, lifespan="off")
