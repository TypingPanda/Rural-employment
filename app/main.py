from fastapi import FastAPI
from sqlalchemy import text
from app.database.connection import engine
from app.routes import candidates, jobs, messages, profile_tools, fraud_tools

app = FastAPI(
    title="Rural Employment Connect - Core Backend",
    docs_url=None,
    redoc_url=None,
)

app.include_router(messages.router)
app.include_router(candidates.router)
app.include_router(jobs.router)
app.include_router(profile_tools.router)
app.include_router(fraud_tools.router)


@app.get("/")
def home():
    return {"message": "Employment Backend Running"}


@app.get("/health")
def health():
    with engine.connect() as c:
        c.execute(text("SELECT 1"))
    return {"db": "ok"}