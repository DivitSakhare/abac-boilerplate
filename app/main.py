from fastapi import FastAPI

from app import auth
from app.database import Base, engine
from app.routes import documents as document_routes

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="ABAC Boilerplate",
    description="Minimal FastAPI + SQLAlchemy example of Attribute-Based Access Control.",
)

app.include_router(auth.router)
app.include_router(document_routes.router)


@app.get("/health")
def health():
    return {"status": "ok"}
