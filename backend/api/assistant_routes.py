# Sohbet API'si: soru saklanmaz, yalnızca okuma yapılır. Önceki sorunun bağlamı istemciden doğrulanarak alınır.
from typing import Literal
from fastapi import APIRouter, Depends
from pydantic import Field, field_validator
from datetime import datetime
from backend.api.routes import authenticated, database
from backend.schemas import Input
from backend.services import assistant

router = APIRouter(prefix="/api/assistant", tags=["Assistant"])


class Context(Input):
    topic: Literal[tuple(assistant.TOPICS)]
    devices: list[int] = Field(default_factory=list, max_length=50)
    switches: list[int] = Field(default_factory=list, max_length=50)
    port: int | None = Field(default=None, ge=1, le=999)
    user: int | None = None
    period: list[str] | None = Field(default=None, min_length=2, max_length=2)

    @field_validator("period")
    @classmethod
    def dates(cls, value):
        for item in value or ():
            if datetime.fromisoformat(item).tzinfo is None:
                raise ValueError("Tarih saat dilimi içermelidir.")
        return value


class Question(Input):
    question: str = Field(min_length=2, max_length=300)
    language: Literal["tr", "en"] = "tr"
    context: Context | None = None


@router.post("")
def ask(data: Question, user=Depends(authenticated), db=Depends(database)):
    previous = data.context.model_dump() if data.context else None
    return assistant.answer(db, data.question, data.language, previous, user)
