from fastapi import FastAPI

from app.api import admin, auth, query
from app.config import settings

# Fail at boot rather than serving forgeable tokens (see Settings.validate_secrets).
settings.validate_secrets()

app = FastAPI(title="ADV RAG", version="0.1.0")
app.include_router(admin.router)
app.include_router(auth.router)
app.include_router(query.router)
