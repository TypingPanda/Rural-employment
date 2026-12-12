from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from app.database.connection import engine
from app.security import require_internal_api_key
from app.services import audit_service

router = APIRouter(prefix="/candidates")


@router.get(
    "/{candidate_id}",
    dependencies=[Depends(require_internal_api_key)],
)
def get_candidate(candidate_id: int):
    with engine.connect() as c:
        row = c.execute(text("""SELECT candidate_id, name, skills, experience_years, district, preferred_job,
                                min_pay, start_date, availability, language FROM candidates
                                WHERE candidate_id=:i"""), {"i": candidate_id}).mappings().first()
    if not row:
        raise HTTPException(404, "Candidate not found")
    return dict(row)

@router.delete(
    "/{candidate_id}",
    dependencies=[Depends(require_internal_api_key)],
)
def delete_candidate(candidate_id: int):
    """'delete my data' command (DPDP). F2 designs the chat flow, B1 calls this."""
    with engine.begin() as c:
        res = c.execute(text("DELETE FROM candidates WHERE candidate_id=:i"), {"i": candidate_id})
        if res.rowcount == 0:
            raise HTTPException(404, "Candidate not found")
        audit_service.log(c, f"candidate:{candidate_id}", "data_deleted", "candidate", candidate_id)
    return {"status": "deleted"}
