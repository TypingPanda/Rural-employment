from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.database.connection import engine, readonly_engine
from app.security import require_internal_api_key, require_reviewer
from app.services import audit_service, fraud_service
from app.services.embedding_service import embed

router = APIRouter()


class JobIn(BaseModel):
    employer_id: int
    title: str
    description: str
    district: str
    salary: Optional[int] = Field(default=None, ge=0)
    experience_required: float = Field(default=0, ge=0)
    skills_required: list[str] = Field(default_factory=list)
    job_type: Optional[str] = None
    start_date: Optional[date] = None


def make_job_text(job) -> str:
    return " ".join([
        f"Job title: {job.title}",
        f"Description: {job.description}",
        f"District: {job.district}",
        f"Required skills: {', '.join(job.skills_required)}",
        f"Job type: {job.job_type or 'Not specified'}",
    ])


@router.post(
    "/jobs",
    dependencies=[Depends(require_internal_api_key)],
)
def submit_job(job: JobIn):
    """Post a job, calculate blended fraud risk, and store its embedding."""

    # 1. Confirm the employer exists and retrieve its trust information.
    with engine.connect() as c:
        employer = c.execute(
            text("""
                SELECT employer_id, trust_score, verification_status
                FROM employers
                WHERE employer_id = :e
            """),
            {"e": job.employer_id},
        ).mappings().first()

    if not employer:
        raise HTTPException(404, "Employer not found")

    # 2. Generate the job embedding.
    vector = embed(make_job_text(job))
    vector_string = "[" + ",".join(map(str, vector)) + "]"

    # 3. Calculate the three risk components.
    rules_score, rule_reasons = fraud_service.rule_score(
        job.description,
        job.salary,
        job.experience_required,
    )

    ai_result = fraud_service.ai_score(
        title=job.title,
        description=job.description,
        district=job.district,
        salary=job.salary,
        experience_required=job.experience_required,
        skills_required=job.skills_required,
    )

    trust_component = fraud_service.employer_trust_risk(
        employer["trust_score"],
        employer["verification_status"],
    )

    # Use a neutral AI score if AI is unavailable, but force manual review.
    ai_available = ai_result["available"]
    ai_component = ai_result["score"] if ai_available else 50

    risk_score = fraud_service.combined_risk_score(
        rules_score,
        ai_component,
        trust_component,
    )

    if fraud_service.UPFRONT_FEE_REASON in rule_reasons:
        risk_score = max(risk_score, 61)

    level = fraud_service.tier(risk_score)
    status = fraud_service.STATUS_FOR_TIER[level]

    if not ai_available and status == "live":
        status = "needs_info"

    # High-risk listings remain held even if AI is unavailable.
    reasons = list(dict.fromkeys(
        rule_reasons + ai_result["reasons"]
    ))

    if not ai_available:
        reasons.append("Manual review required because AI scoring is unavailable")

    # 4. Save the job, fraud assessment and audit event atomically.
    with engine.begin() as c:
        job_id = c.execute(
            text("""
                INSERT INTO jobs (
                    employer_id, title, description, district, salary,
                    experience_required, skills_required, job_type,
                    start_date, status, embedding
                )
                VALUES (
                    :e, :t, :d, :di, :s, :x, :sk, :jt,
                    :sd, :st, CAST(:emb AS vector)
                )
                RETURNING job_id
            """),
            {
                "e": job.employer_id,
                "t": job.title,
                "d": job.description,
                "di": job.district,
                "s": job.salary,
                "x": job.experience_required,
                "sk": job.skills_required,
                "jt": job.job_type,
                "sd": job.start_date,
                "st": status,
                "emb": vector_string,
            },
        ).scalar_one()

        c.execute(
            text("""
                INSERT INTO fraud_records (
                    job_id,
                    rules_score,
                    ai_score,
                    trust_component,
                    risk_score,
                    risk_level,
                    reasons,
                    review_status
                )
                VALUES (
                    :j, :rules, :ai, :trust,
                    :risk, :level, :reasons, 'pending'
                )
            """),
            {
                "j": job_id,
                "rules": rules_score,
                "ai": ai_result["score"],
                "trust": trust_component,
                "risk": risk_score,
                "level": level,
                "reasons": reasons,
            },
        )

        audit_service.log(
            c,
            f"employer:{job.employer_id}",
            "job_submitted",
            "job",
            job_id,
            None,
            {
                "status": status,
                "rules_score": rules_score,
                "ai_score": ai_result["score"],
                "trust_component": trust_component,
                "risk_score": risk_score,
                "risk_level": level,
                "reasons": reasons,
            },
        )

    return {
        "job_id": job_id,
        "status": status,
        "risk_level": level,
        "risk_score": risk_score,
        "rules_score": rules_score,
        "ai_score": ai_result["score"],
        "trust_component": trust_component,
        "ai_available": ai_available,
        "reasons": reasons,
    }

@router.get("/jobs")
def list_jobs(district: Optional[str] = None):
    q = """
        SELECT job_id, title, district, salary, status
        FROM jobs
        WHERE status = 'live'
    """
    params = {}

    if district:
        q += " AND district = :d"
        params["d"] = district

    with readonly_engine.connect() as c:
        return [dict(r) for r in c.execute(text(q), params).mappings()]


@router.get(
    "/review/flagged-jobs",
    dependencies=[Depends(require_reviewer)],
)
def flagged_jobs():
    with engine.connect() as c:
        rows = c.execute(
            text("""
                SELECT
                    j.job_id,
                    j.employer_id,
                    j.title,
                    j.description,
                    j.district,
                    j.salary,
                    j.experience_required,
                    j.skills_required,
                    j.job_type,
                    j.start_date,
                    j.status,

                    e.name AS employer_name,
                    e.verification_status AS employer_verification_status,
                    e.trust_score AS employer_trust_score,

                    f.rules_score,
                    f.ai_score,
                    f.trust_component,
                    f.risk_score,
                    f.risk_level,
                    f.reasons,
                    f.review_status,
                    f.created_at AS flagged_at

                FROM jobs j
                JOIN fraud_records f ON f.job_id = j.job_id
                LEFT JOIN employers e ON e.employer_id = j.employer_id

                WHERE j.status IN ('held', 'needs_info')
                  AND f.review_status = 'pending'

                ORDER BY f.risk_score DESC, f.created_at DESC
            """)
        ).mappings()

        return [dict(r) for r in rows]


@router.get(
    "/review/audit-history",
    dependencies=[Depends(require_reviewer)],
)
def audit_history(
    job_id: Optional[int] = None,
    limit: int = Query(default=50, ge=1, le=100),
):
    query = """
        SELECT
            audit_id,
            actor,
            action,
            entity,
            entity_id,
            old_value,
            new_value,
            created_at
        FROM audit_logs
    """
    params = {"limit": limit}

    if job_id is not None:
        query += """
            WHERE entity = :entity
              AND entity_id = :entity_id
        """
        params["entity"] = "job"
        params["entity_id"] = str(job_id)
    else:
        query += """
            WHERE entity IN (:job_entity, :employer_entity)
        """
        params["job_entity"] = "job"
        params["employer_entity"] = "employer"

    query += """
        ORDER BY created_at DESC, audit_id DESC
        LIMIT :limit
    """

    with engine.connect() as c:
        rows = c.execute(text(query), params).mappings().all()

    return jsonable_encoder([dict(row) for row in rows])


class Decision(BaseModel):
    decision: str
    reviewer: str


@router.patch(
    "/review/jobs/{job_id}",
    dependencies=[Depends(require_reviewer)],
)
def review_job(job_id: int, d: Decision):
    new_status = {
        "approved": "live",
        "rejected": "rejected",
        "hold": "held",
    }.get(d.decision)

    if not new_status:
        raise HTTPException(
            400, "decision must be approved, rejected or hold"
        )
    if not d.reviewer.strip():
        raise HTTPException(400, "reviewer must not be blank")

    with engine.begin() as c:
        job = c.execute(
            text("""
                SELECT j.status, j.employer_id, e.trust_score
                FROM jobs j
                JOIN employers e ON e.employer_id = j.employer_id
                WHERE j.job_id = :j
                FOR UPDATE OF j, e
            """),
            {"j": job_id},
        ).mappings().first()

        if job is None:
            raise HTTPException(404, "Job not found")

        previous = c.execute(
            text("""
                SELECT new_value
                FROM audit_logs
                WHERE entity = 'job' AND entity_id = :j
                  AND action = 'review_decision'
                ORDER BY audit_id DESC
                LIMIT 1
            """),
            {"j": str(job_id)},
        ).mappings().first()
        previous_review = previous["new_value"] if previous else None
        previous_effect = 0
        if previous_review is not None and not isinstance(previous_review, dict):
            raise HTTPException(409, "Previous review audit is invalid")
        has_previous_effect = previous_review is not None and "trust_effect" in previous_review
        if has_previous_effect:
            previous_effect = previous_review["trust_effect"]
            if not isinstance(previous_effect, int) or isinstance(previous_effect, bool):
                raise HTTPException(409, "Previous trust adjustment is invalid")

        old_trust = job["trust_score"]
        if has_previous_effect and previous_review.get("decision") == d.decision:
            new_trust = old_trust
            trust_effect = previous_effect
        else:
            base_trust = max(0, min(100, old_trust - previous_effect))
            adjustment = {"approved": 5, "rejected": -15, "hold": 0}[d.decision]
            new_trust = max(0, min(100, base_trust + adjustment))
            trust_effect = new_trust - base_trust

        c.execute(
            text("UPDATE jobs SET status = :s WHERE job_id = :j"),
            {"s": new_status, "j": job_id},
        )

        c.execute(
            text("UPDATE employers SET trust_score = :score WHERE employer_id = :e"),
            {"score": new_trust, "e": job["employer_id"]},
        )

        c.execute(
            text("""
                UPDATE fraud_records
                SET review_status = :r, reviewed_by = :b
                WHERE job_id = :j
            """),
            {"r": d.decision, "b": d.reviewer, "j": job_id},
        )

        audit_service.log(
            c,
            f"reviewer:{d.reviewer}",
            "review_decision",
            "job",
            job_id,
            {"status": job["status"], "trust_score": old_trust},
            {
                "status": new_status,
                "decision": d.decision,
                "reviewer": d.reviewer,
                "trust_score": new_trust,
                "trust_effect": trust_effect,
            },
        )

    return {"job_id": job_id, "status": new_status}
