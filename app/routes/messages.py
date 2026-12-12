
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator

from app.security import require_b1_shared_secret
from app.services.agent_service import process_message as run_agent

router = APIRouter()


class IncomingMessage(BaseModel):
    user_id: str
    message: str
    language: str = "en"
    input_type: Literal["text", "voice", "button"] = "text"

    @field_validator("user_id", "message")
    @classmethod
    def require_nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Must not be blank")
        return value


class JobCard(BaseModel):
    job_id: int
    title: str
    location: str
    pay: Optional[int] = None
    match_score: int
    reason: str


class Reply(BaseModel):
    status: str
    reply: str
    needs_confirmation: bool = False
    draft_profile: Optional[dict] = None
    jobs: list[JobCard] = []


@router.post(
    "/process-message",
    response_model=Reply,
    dependencies=[Depends(require_b1_shared_secret)],
)
def process_message(body: IncomingMessage):
    try:
        result = run_agent(
            body.user_id,
            body.message,
            body.language,
        )
        return Reply(**result)

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Message processing failed",
        )
