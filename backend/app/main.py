"""SGR Mailer web server: the API, Google sign-in, and the built web pages."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .config import get_settings
from .db import init_engine, session_scope
from .routers import admin, api, auth, public, team
from .security import UserError
from .services import orgs, sender

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
FRONTEND = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"


def create_app(start_background=True):
    settings = get_settings()
    settings.check()

    @asynccontextmanager
    async def lifespan(app):
        init_engine()
        with session_scope() as db:
            orgs.ensure_all(db)
        sender.recover_after_restart()
        if start_background:
            sender.bounce_loop()
        yield

    app = FastAPI(title=settings.product_name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, session_cookie="sgrmailer_session",
                       max_age=14 * 24 * 3600, same_site="lax", https_only=settings.secure_cookies)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; "
                                "script-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                                "form-action 'self' https://accounts.google.com")
        if settings.secure_cookies:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.url.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.exception_handler(UserError)
    async def user_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request, exc):
        return JSONResponse({"detail": "Some of the information sent was not valid. Reload the page and try again."},
                            status_code=422)

    app.include_router(auth.router)
    app.include_router(api.router)
    app.include_router(admin.router)
    app.include_router(team.router)
    app.include_router(public.router)

    @app.get("/healthz")
    def health():
        return {"ok": True}

    if FRONTEND.is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            if path.startswith(("api/", "auth/", "stripe/")):
                raise HTTPException(404)
            f = (FRONTEND / path).resolve()
            if path and f.is_file() and FRONTEND.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
