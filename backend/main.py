"""The Workbench API: the website's only source of numbers.

    uv run python -m uvicorn backend.main:app --port 8000      (or: uv run python -m invoke dev-all)

Docs at http://localhost:8000/docs. Local only for now: no sign-in, so don't expose it beyond this machine.
"""

from fastapi import FastAPI

from backend.routers import analysis, book

app = FastAPI(title="The Workbench API", version="0.1.0")
app.include_router(book.router)
app.include_router(analysis.router)


@app.get("/health")
def health():
    return {"status": "ok"}
