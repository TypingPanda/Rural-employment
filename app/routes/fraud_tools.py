
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.database.connection import engine
from app.security import require_internal_api_key
from app.services import audit_service

router = APIRouter(prefix="/tools", tags=["Fraud Tools"])


class ListingToolInput(BaseModel):
    job_id: int = Field(gt=0)


@router.post(
    "/score_listing",
    dependencies=[Depends(require_internal_api_key)],
)
def score_listing(data: ListingToolInput):
    """Retrieve the stored fraud assessment for a job."""

    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT
                    j.job_id,
                    j.title,
                    j.status,
                    f.rules_score,
                    f.ai_score,
                    f.trust_component,
                    f.risk_score,
                    f.risk_level,
                    f.reasons,
                    f.review_status
                FROM jobs j
                JOIN fraud_records f USING (job_id)
                WHERE j.job_id = :job_id
            """),
            {"job_id": data.job_id},
        ).mappings().first()

    if not row:
        raise HTTPException(404, "Listing not found")

    return dict(row)


@router.post(
    "/request_approval",
    dependencies=[Depends(require_internal_api_key)],
)
def request_approval(data: ListingToolInput):
    """Request human review of a held or flagged listing."""

    with engine.begin() as conn:
        row = conn.execute(
            text("""
                SELECT
                    j.job_id,
                    j.title,
                    j.status,
                    f.risk_score,
                    f.risk_level,
                    f.review_status
                FROM jobs j
                JOIN fraud_records f USING (job_id)
                WHERE j.job_id = :job_id
                FOR UPDATE OF j, f
            """),
            {"job_id": data.job_id},
        ).mappings().first()

        if not row:
            raise HTTPException(404, "Listing not found")

        if row["status"] not in ("held", "needs_info"):
            raise HTTPException(
                409,
                "Only held or flagged listings can request review",
            )

        if row["review_status"] in ("approved", "rejected"):
            raise HTTPException(
                409,
                "This listing has already received a review decision",
            )

        conn.execute(
            text("""
                UPDATE fraud_records
                SET review_status = 'pending'
                WHERE job_id = :job_id
            """),
            {"job_id": data.job_id},
        )

        audit_service.log(
            conn,
            "agent",
            "review_requested",
            "job",
            data.job_id,
            {"review_status": row["review_status"]},
            {"review_status": "pending"},
        )

    return {
        "job_id": data.job_id,
        "status": row["status"],
        "review_status": "pending",
        "message": "Listing is awaiting human reviewer approval.",
    }
