from fastapi import FastAPI

from app.api import admin, auth

app = FastAPI(title="ADV RAG", version="2.1")
app.include_router(admin.router)
app.include_router(auth.router)
