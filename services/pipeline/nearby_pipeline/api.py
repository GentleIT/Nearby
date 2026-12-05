"""HTTP-сервис конвейера: чат с картой (RAG). Go-API проксирует сюда POST /api/chat."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import chat

app = FastAPI(title="Nearby pipeline")


class ChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/chat", response_model=chat.Answer)
def chat_endpoint(req: ChatRequest) -> chat.Answer:
    try:
        return chat.answer(req.question)
    except Exception as e:  # отдаём клиенту понятную ошибку, подробности — в лог
        raise HTTPException(status_code=502, detail=f"chat failed: {type(e).__name__}") from e
