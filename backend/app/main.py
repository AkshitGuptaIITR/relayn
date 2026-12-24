from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from app.api.auth import router as auth_router
from app.api.career import router as career_router
from app.api.google_oauth import router as google_oauth_router
from app.api.opportunity_actions import router as opportunity_actions_router
from app.api.planner import router as planner_router
from app.api.settings import router as settings_router
from app.api.sync import router as sync_router
from app.core.config import ROOT_DIR

FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"


def create_app() -> FastAPI:
    """Application factory for Relayn backend."""
    app = FastAPI(
        title="Relayn API",
        description="Autonomous AI Career Management Agent API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    # Register routers
    app.include_router(auth_router)
    app.include_router(career_router)
    app.include_router(opportunity_actions_router)
    app.include_router(planner_router)
    app.include_router(google_oauth_router)
    app.include_router(settings_router)
    app.include_router(sync_router)

    @app.get("/api/health")
    async def health_check():
        return {"status": "ok", "app": "relayn", "version": "0.1.0"}

    # Catch-all 404 handler for unknown /api/* routes
    @app.api_route("/api/{path_name:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
    async def api_not_found(request: Request, path_name: str):
        return JSONResponse(
            status_code=404,
            content={"error": "Not Found", "message": f"API route '/api/{path_name}' not found"},
        )

    mount_frontend(app, FRONTEND_DIST)
    return app


def mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built frontend when it exists, so the whole app runs on one port without Node."""
    index = dist / "index.html"
    if not index.is_file():
        return

    root = dist.resolve()

    @app.get("/{path_name:path}", include_in_schema=False)
    async def frontend(path_name: str):
        target = (root / path_name).resolve()
        if path_name and target.is_relative_to(root) and target.is_file():
            return FileResponse(target)
        # Every other path is a page of the single-page app
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
