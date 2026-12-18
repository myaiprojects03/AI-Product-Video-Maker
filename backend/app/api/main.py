"""The web API.   Run it with:   python backend/scripts/serve.py"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..config import ROOT
from .auth import AccountStore, router as auth_router
from .jobs import Runner
from .routes import router
from .store import ProjectStore

# The React dev server (Vite) runs on one of these.
DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def create_app(
    projects_dir: Path | None = None, runner: Runner | None = None, accounts_dir: Path | None = None
) -> FastAPI:
    store = runner.store if runner else ProjectStore(projects_dir or ROOT / "outputs" / "projects")
    runner = runner or Runner(store)
    accounts = AccountStore(accounts_dir or store.root.parent / "accounts")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runner.recover()
        yield

    app = FastAPI(title="AI Product Video Maker", lifespan=lifespan)
    app.state.store, app.state.runner, app.state.accounts = store, runner, accounts
    app.add_middleware(
        CORSMiddleware, allow_origins=DEV_ORIGINS, allow_methods=["*"], allow_headers=["*"], allow_credentials=True,
    )
    app.include_router(auth_router)
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def readable_errors(request: Request, exc: RequestValidationError) -> JSONResponse:
        # One plain sentence the UI can show, instead of FastAPI's list of internals.
        parts = []
        for e in exc.errors():
            where = ".".join(str(x) for x in e["loc"] if x not in ("body", "query", "path"))
            message = e["msg"].removeprefix("Value error, ")
            parts.append(f"{where}: {message}" if where else message)
        return JSONResponse({"detail": "; ".join(parts) or "The request wasn't valid."}, status_code=422)

    return app


app = create_app()
