from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import engine, Base
from app.api.repositories import router as repos_router
from app.api.graph import router as graph_router
from app.api.ai import router as ai_router

# Ensure tables exist (creates missing tables such as code_changes without altering existing ones)
Base.metadata.create_all(bind=engine)


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="RepoMap: AI-Powered Codebase Intelligence Platform",
)

# Local-first app: the UI runs on localhost. Credentials are never required.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API routes
app.include_router(repos_router, prefix=settings.API_V1_STR)
app.include_router(graph_router, prefix=settings.API_V1_STR)
app.include_router(ai_router, prefix=settings.API_V1_STR)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "auth": "disabled",
    }


@app.get("/")
def root():
    return {
        "message": "Welcome to RepoMap API",
        "docs": "/docs",
        "health": "/health",
        "accounts": "disabled (local-first)",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
