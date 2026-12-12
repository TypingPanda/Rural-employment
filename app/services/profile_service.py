
import json
from datetime import date
from sqlalchemy import text

from app.database.connection import engine
from app.services import audit_service


PROFILE_FIELDS = {
    "name",
    "skills",
    "experience_years",
    "district",
    "preferred_job",
    "min_pay",
    "start_date",
    "availability",
    "language",
    "is_adult",
}


def validate_profile(draft: dict) -> dict:
    """Validate profile data in Python before storing it."""

    if not isinstance(draft, dict):
        raise ValueError("Profile must be a dictionary")

    profile = {
        "name": None,
        "skills": [],
        "experience_years": None,
        "district": None,
        "preferred_job": None,
        "min_pay": None,
        "start_date": None,
        "availability": None,
        "language": None,
        "is_adult": None,
    }

    for field in PROFILE_FIELDS:
        if field in draft:
            profile[field] = draft[field]

    for field in ("name", "district", "preferred_job", "language"):
        value = profile[field]
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{field} must be text")
            profile[field] = value.strip() or None

    if not isinstance(profile["skills"], list):
        raise ValueError("Skills must be a list")

    profile["skills"] = [
        skill.strip()
        for skill in profile["skills"]
        if isinstance(skill, str) and skill.strip()
    ]

    years = profile["experience_years"]
    if years is not None:
        try:
            years = float(years)
        except (ValueError, TypeError):
            raise ValueError("Invalid experience years")

        if not 0 <= years <= 99:
            raise ValueError("Experience must be between 0 and 99 years")

        profile["experience_years"] = years

    pay = profile["min_pay"]
    if pay is not None:
        if isinstance(pay, bool):
            raise ValueError("Invalid minimum pay")
        try:
            pay = int(pay)
        except (ValueError, TypeError):
            raise ValueError("Invalid minimum pay")

        if pay < 0:
            raise ValueError("Minimum pay cannot be negative")

        profile["min_pay"] = pay

    start_date = profile["start_date"]
    if start_date is not None:
        try:
            date.fromisoformat(start_date)
        except (ValueError, TypeError):
            raise ValueError("Start date must use YYYY-MM-DD")

    if profile["availability"] not in (None, "full_time", "part_time"):
        raise ValueError("Invalid availability")

    if profile["is_adult"] not in (None, True, False):
        raise ValueError("Invalid adult confirmation")

    return profile


def save_draft(phone_hash: str, draft: dict) -> dict:
    """Store a validated profile draft pending candidate confirmation."""

    if not phone_hash:
        raise ValueError("Phone hash is required")

    profile = validate_profile(draft)

    serialized = json.dumps(profile)

    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO pending_profiles (phone_hash, draft, updated_at)
                VALUES (:phone_hash, CAST(:draft AS jsonb), now())
                ON CONFLICT (phone_hash)
                DO UPDATE SET
                    draft = EXCLUDED.draft,
                    updated_at = now()
            """),
            {
                "phone_hash": phone_hash,
                "draft": serialized,
            },
        )

        audit_service.log(
            conn,
            "system",
            "profile_draft_saved",
            "pending_profile",
            phone_hash,
            new=profile,
        )

    return {
        "status": "needs_confirmation",
        "draft": profile,
    }


def confirm_profile(phone_hash: str) -> dict:
    """Save a pending profile only after explicit candidate confirmation."""

    if not phone_hash:
        raise ValueError("Phone hash is required")

    with engine.begin() as conn:
        row = conn.execute(
            text("""
                SELECT draft
                FROM pending_profiles
                WHERE phone_hash = :phone_hash
                FOR UPDATE
            """),
            {"phone_hash": phone_hash},
        ).mappings().first()

        if not row:
            raise ValueError("No pending profile found")

        draft = row["draft"]
        if isinstance(draft, str):
            draft = json.loads(draft)

        profile = validate_profile(draft)

        # Only explicitly confirmed adults can be saved.
        if profile["is_adult"] is not True:
            raise ValueError(
                "Candidate must explicitly confirm they are 18 or older"
            )

        result = conn.execute(
            text("""
                INSERT INTO candidates (
                    phone_hash, name, skills, experience_years,
                    district, preferred_job, min_pay, start_date,
                    availability, language, is_adult, consent_at
                )
                VALUES (
                    :phone_hash, :name, :skills, :experience_years,
                    :district, :preferred_job, :min_pay,
                    CAST(:start_date AS date),
                    :availability, :language, TRUE, now()
                )
                ON CONFLICT (phone_hash)
                DO UPDATE SET
                    name = COALESCE(EXCLUDED.name, candidates.name),
                    skills = CASE
                        WHEN cardinality(EXCLUDED.skills) > 0
                        THEN EXCLUDED.skills
                        ELSE candidates.skills
                    END,
                    experience_years = COALESCE(
                        EXCLUDED.experience_years, candidates.experience_years
                    ),
                    district = COALESCE(EXCLUDED.district, candidates.district),
                    preferred_job = COALESCE(
                        EXCLUDED.preferred_job, candidates.preferred_job
                    ),
                    min_pay = COALESCE(EXCLUDED.min_pay, candidates.min_pay),
                    start_date = COALESCE(
                        EXCLUDED.start_date, candidates.start_date
                    ),
                    availability = COALESCE(
                        EXCLUDED.availability, candidates.availability
                    ),
                    language = COALESCE(EXCLUDED.language, candidates.language),
                    is_adult = TRUE,
                    consent_at = now(),
                    updated_at = now()
                RETURNING candidate_id, consent_at
            """),
            {
                "phone_hash": phone_hash,
                "name": profile["name"],
                "skills": profile["skills"],
                "experience_years": profile["experience_years"],
                "district": profile["district"],
                "preferred_job": profile["preferred_job"],
                "min_pay": profile["min_pay"],
                "start_date": profile["start_date"],
                "availability": profile["availability"],
                "language": profile["language"],
            },
        ).mappings().one()

        candidate_id = result["candidate_id"]

        audit_service.log(
            conn,
            f"candidate:{candidate_id}",
            "profile_consent_given",
            "candidate",
            candidate_id,
            new={
                "consent_at": result["consent_at"].isoformat(),
                "profile": profile,
            },
        )

        conn.execute(
            text("""
                DELETE FROM pending_profiles
                WHERE phone_hash = :phone_hash
            """),
            {"phone_hash": phone_hash},
        )

    return {
        "status": "saved",
        "candidate_id": candidate_id,
        "consent_at": result["consent_at"].isoformat(),
    }
