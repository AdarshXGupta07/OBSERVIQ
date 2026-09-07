from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from app.config import settings
from app.routers import analytics, anomalies, health, teams, traces

VERSION = "0.5.0"

app = FastAPI(
    title="ObservIQ API",
    description="AI Application Observability Platform",
    version=VERSION,
)

# CORS_ORIGINS is a comma-separated allowlist; "*" opens it to any origin.
# Credentials are never allowed alongside a wildcard — browsers reject that
# combination, and the API authenticates with a Bearer token anyway.
if settings.cors_origins.strip() in ("", "*"):
    allow_origins = ["*"]
else:
    allow_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(health.router, tags=["Health"])
app.include_router(teams.router)
app.include_router(traces.router)
app.include_router(analytics.router)
app.include_router(anomalies.router)


@app.get("/")
async def root():
    return {
        "message": "ObservIQ API is running",
        "docs": "/docs",
        "version": VERSION,
    }


def custom_openapi():
    """Advertise Bearer auth on every route except the public ones."""
    if app.openapi_schema:
        return app.openapi_schema

    schema = get_openapi(title="ObservIQ API", version=VERSION, routes=app.routes)

    schema.setdefault("components", {})["securitySchemes"] = {
        "BearerAuth": {"type": "http", "scheme": "bearer"}
    }

    public = {("/", "get"), ("/health", "get"), ("/teams/register", "post")}

    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if (path, method) not in public:
                operation["security"] = [{"BearerAuth": []}]

    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi
