
import json
from decimal import Decimal, InvalidOperation

from sqlalchemy import text

from app.config import settings
from app.database.connection import readonly_engine
from app.services.embedding_service import embed
from app.services.groq_client import create_groq_client


def _to_decimal(value, field_name):
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a finite numeric value")

    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field_name} must be a finite numeric value") from None

    if not number.is_finite():
        raise ValueError(f"{field_name} must be a finite numeric value")

    return number


def normalize_min_pay(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _to_decimal(value, "min_pay")


def get_pay_status(salary, min_pay):
    min_pay = normalize_min_pay(min_pay)
    if salary is None:
        return "not_stated"

    salary = _to_decimal(salary, "salary")

    if min_pay is None or salary >= min_pay:
        return "meets_minimum" if min_pay is not None else "no_minimum"
    if salary >= min_pay * Decimal("0.90"):
        return "slightly_below"
    return "below_threshold"


def _pay_warning(status):
    if status == "not_stated":
        return "Pay is not stated."
    if status == "slightly_below":
        return "Pay is slightly below your ask."
    return ""


def _preserve_pay_warning(reason, status, max_length=None):
    warnings = (
        "Pay is not stated.",
        "Pay is slightly below your ask.",
    )
    for warning in warnings:
        reason = reason.replace(warning, "").rstrip()

    warning = _pay_warning(status)
    if warning:
        available = max_length - len(warning) if max_length is not None else None
        if available is not None:
            reason = reason[:max(0, available)].rstrip()
        reason = f"{reason} {warning}" if reason else warning
    elif max_length is not None:
        reason = reason[:max_length]

    return reason


def build_candidate_text(profile):
    skills = profile.get("skills") or []

    return " ".join([
        f"Looking for: {profile.get('preferred_job') or ''}",
        f"Skills: {', '.join(skills)}",
        f"Experience: {profile.get('experience_years') or 0} years",
        f"District: {profile.get('district') or ''}",
        f"Availability: {profile.get('availability') or ''}",
        f"Language: {profile.get('language') or ''}",
    ])


def retrieve_top_20(profile):
    query_vector = embed(build_candidate_text(profile))
    vector_string = "[" + ",".join(map(str, query_vector)) + "]"

    params = {
        "embedding": vector_string,
        "district": profile.get("district"),
        "min_pay": normalize_min_pay(profile.get("min_pay")),
        "start_date": str(profile["start_date"]) if profile.get("start_date") else None,
    }

    query = text("""
        SELECT job_id, title, description, district, salary,
            experience_required, skills_required, job_type, start_date,
            (embedding <=> CAST(:embedding AS vector)) AS distance
        FROM jobs
        WHERE status = 'live'
          AND embedding IS NOT NULL
          AND (
              CAST(:district AS TEXT) IS NULL
              OR LOWER(district) = LOWER(CAST(:district AS TEXT))
          )
          AND (
              CAST(:min_pay AS NUMERIC) IS NULL
              OR salary IS NULL
              OR salary >= CAST(:min_pay AS NUMERIC) * 0.90
          )
          AND (
              CAST(:start_date AS DATE) IS NULL
              OR start_date <= CAST(:start_date AS DATE)
          )
        ORDER BY embedding <=> CAST(:embedding AS vector)
        LIMIT 20
    """)

    with readonly_engine.connect() as conn:
        rows = conn.execute(query, params).mappings().all()

    return [dict(row) for row in rows]


def fallback_score(job, profile):
    distance = float(job["distance"])
    semantic = max(0.0, min(1.0, 1.0 - distance))

    candidate_skills = {
        str(skill).lower()
        for skill in (profile.get("skills") or [])
    }
    job_skills = {
        str(skill).lower()
        for skill in (job.get("skills_required") or [])
    }

    skill_match = (
        len(candidate_skills & job_skills) / len(job_skills)
        if job_skills else 0.5
    )

    candidate_exp = float(profile.get("experience_years") or 0)
    required_exp = float(job.get("experience_required") or 0)
    experience_match = 1.0 if candidate_exp >= required_exp else 0.0

    score = (
        semantic * 60
        + skill_match * 25
        + experience_match * 15
    )

    min_pay = normalize_min_pay(profile.get("min_pay"))
    pay_status = get_pay_status(job.get("salary"), min_pay)
    score = round(score)
    if pay_status == "slightly_below":
        score -= 5

    return max(0, score)


def make_reason(job, profile):
    skills = job.get("skills_required") or []

    candidate_skills = {
        str(skill).lower()
        for skill in (profile.get("skills") or [])
    }

    matched = [
        skill for skill in skills
        if str(skill).lower() in candidate_skills
    ]

    if matched:
        reason = "Your skills match: " + ", ".join(matched[:3]) + "."
    elif job.get("experience_required") is not None:
        reason = (
            f"This job matches your preferred work. "
            f"Required experience: {job['experience_required']} years."
        )
    else:
        reason = "This job is a relevant match for your preferences."

    status = get_pay_status(job.get("salary"), profile.get("min_pay"))
    warning = _pay_warning(status)
    if warning:
        reason += " " + warning

    return reason


def rerank_with_groq(jobs, profile):
    if not settings.groq_api_key:
        raise RuntimeError("Groq API key is not configured")

    # Send only the retrieved top 20 and relevant profile fields.
    safe_jobs = [
        {
            "job_id": job["job_id"],
            "title": job["title"],
            "description": job["description"],
            "district": job["district"],
            "salary": job["salary"],
            "experience_required": job["experience_required"],
            "skills_required": job["skills_required"] or [],
            "match_score": job["match_score"],
            "pay_status": job["pay_status"],
        }
        for job in jobs
    ]

    candidate = {
        "preferred_job": profile.get("preferred_job"),
        "skills": profile.get("skills") or [],
        "experience_years": profile.get("experience_years"),
        "district": profile.get("district"),
        "min_pay": profile.get("min_pay"),
    }

    client = create_groq_client(settings.groq_api_key)

    completion = client.chat.completions.create(
        model=settings.groq_model,
        messages=[
            {
                "role": "system",
                "content": (
                    "You rank job listings for a candidate. "
                    "Use only the supplied candidate and job data. "
                    "Rank by relevance, considering match_score and pay_status. "
                    "When relevance is comparable, prefer jobs meeting the "
                    "candidate's pay expectation over slightly-below-pay jobs. "
                    "Return JSON with a 'matches' array containing up to 3 "
                    "objects: job_id, relevance_score (0-100), and reason. "
                    "Every job_id must come from the supplied listings. "
                    "Use relevance_score for job relevance before the final "
                    "score adjustment; do not ignore match_score or pay_status. "
                    "Reasons must cite actual job fields. Never invent facts."
                ),
            },
            {
                "role": "user",
                "content": json.dumps({
                    "candidate": candidate,
                    "jobs": safe_jobs,
                }, default=str),
            },
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )

    data = json.loads(completion.choices[0].message.content)
    return data.get("matches", [])


def search_jobs(profile):
    profile = dict(profile)
    profile["min_pay"] = normalize_min_pay(profile.get("min_pay"))

    candidates = retrieve_top_20(profile)

    if not candidates:
        return []

    by_id = {job["job_id"]: job for job in candidates}

    # Calculate fallback scores before attempting AI reranking.
    for job in candidates:
        job["match_score"] = fallback_score(job, profile)
        job["pay_status"] = get_pay_status(job.get("salary"), profile["min_pay"])
        job["reason"] = make_reason(job, profile)

    candidates.sort(
        key=lambda job: job["match_score"],
        reverse=True,
    )

    try:
        ranked = rerank_with_groq(candidates, profile)

        results = []
        used_ids = set()

        for item in ranked:
            try:
                job_id = int(item["job_id"])
            except (KeyError, TypeError, ValueError):
                continue

            if job_id not in by_id or job_id in used_ids:
                continue

            job = by_id[job_id]
            relevance_score = _to_decimal(
                item["relevance_score"], "Groq relevance_score"
            )
            if relevance_score < 0 or relevance_score > 100:
                raise ValueError("Groq relevance_score must be between 0 and 100")

            used_ids.add(job_id)

            reason = item.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                reason = job["reason"]
            reason = _preserve_pay_warning(
                reason, job["pay_status"], max_length=300
            )

            results.append({
                "job_id": job_id,
                "title": job["title"],
                "location": job["district"],
                "pay": job["salary"],
                "match_score": job["match_score"],
                "reason": reason[:300],
                "_combined_score": relevance_score * 2 + job["match_score"],
            })

        if results:
            results.sort(key=lambda result: result["_combined_score"], reverse=True)
            for result in results:
                del result["_combined_score"]
            results = results[:3]
            return results

    except Exception:
        # Groq unavailable or invalid response: use Python ranking.
        pass

    return [
        {
            "job_id": job["job_id"],
            "title": job["title"],
            "location": job["district"],
            "pay": job["salary"],
            "match_score": job["match_score"],
            "reason": job["reason"],
        }
        for job in candidates[:3]
    ]
