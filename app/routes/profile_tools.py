from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.services.llm_service import extract_profile
from app.services.profile_service import save_draft, confirm_profile
from app.security import hash_phone, require_internal_api_key

router = APIRouter(prefix="/profile", tags=["Profile Tools"])


class ProfileMessage(BaseModel):
    user_id: str
    message: str


class ProfileConfirmation(BaseModel):
    user_id: str


class FollowupRequest(BaseModel):
    missing_fields: list[str] = Field(default_factory=list)
    questions_asked: int = 0


FOLLOWUP_QUESTIONS = {
    "name": "What is your name?",
    "skills": "What work skills or tasks can you do?",
    "experience_years": "How many years of experience do you have?",
    "district": "Which district do you live in?",
    "preferred_job": "What type of job are you looking for?",
    "is_adult": "Are you 18 years or older?",
}


@router.post(
    "/save_profile",
    dependencies=[Depends(require_internal_api_key)],
)
def save_profile(data: ProfileMessage):
    """Extract profile details and save them as a pending draft."""
    try:
        draft = extract_profile(data.message)
        result = save_draft(hash_phone(data.user_id), draft)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=500, detail="Could not save profile")


@router.post(
    "/confirm_profile",
    dependencies=[Depends(require_internal_api_key)],
)
def confirm_candidate_profile(data: ProfileConfirmation):
    """Confirm and permanently save a pending candidate profile."""
    try:
        return confirm_profile(hash_phone(data.user_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post(
    "/ask_followup",
    dependencies=[Depends(require_internal_api_key)],
)
def ask_followup(data: FollowupRequest):
    """Return at most three unanswered profile questions per turn."""
    if data.questions_asked < 0:
        raise HTTPException(status_code=400, detail="Invalid question count")

    remaining = max(0, 3 - data.questions_asked)

    questions = [
        FOLLOWUP_QUESTIONS[field]
        for field in data.missing_fields
        if field in FOLLOWUP_QUESTIONS
    ][:remaining]

    return {
        "questions": questions,
        "questions_returned": len(questions),
        "limit_per_turn": 3,
    }