
import json
import re
from datetime import date
from app.config import settings
from app.services.groq_client import create_groq_client


PROFILE_FIELDS = {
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


def explicit_adult_status(message: str) -> bool | None:
    normalized = " ".join(message.casefold().split()).strip(" .!?।")
    declarations = {
        "i am 18 or older": True,
        "i am under 18": False,
        "मेरी उम्र 18 साल या उससे अधिक है": True,
        "मेरी उम्र 18 साल से कम है": False,
        "ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷ ಅಥವಾ ಹೆಚ್ಚು": True,
        "ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷಕ್ಕಿಂತ ಕಡಿಮೆ": False,
    }
    patterns = (
        r"(?:^|[.!?;।]\s*)(?:i am|i'm|my age is)\s+(\d{1,3})(?:\s+years?\s+old)?(?=\s*(?:[.,!?;]|$))",
        r"(?:^|[.!?;।]\s*)मेरी उम्र\s+(\d{1,3})\s+साल है(?=\s*(?:[.,!?;।]|$))",
        r"(?:^|[.!?;।]\s*)ನನ್ನ ವಯಸ್ಸು\s+(\d{1,3})\s+ವರ್ಷ(?=\s*(?:[.,!?;।]|$))",
    )
    ages = [int(match) for pattern in patterns for match in re.findall(pattern, normalized)]
    statuses = [age >= 18 for age in ages if 0 < age <= 120]
    for sentence in re.split(r"[.!?;।]+", normalized):
        phrase = sentence.strip()
        if phrase in declarations:
            statuses.append(declarations[phrase])
    if statuses and len(set(statuses)) == 1 and len(ages) == len([a for a in ages if 0 < a <= 120]):
        return statuses[0]
    return None


def extract_profile(message: str, existing_profile: dict | None = None) -> dict:
    """Extract only candidate details explicitly stated in the message."""

    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not configured")

    client = create_groq_client(settings.groq_api_key)

    completion = client.chat.completions.create(
        model=settings.groq_model,
        messages=[
            {
                "role": "system",
                "content": f"""
You extract candidate employment profile information.

Return ONLY a valid JSON object with these fields:
name, skills, experience_years, district, preferred_job,
min_pay, start_date, availability, language, is_adult.

Rules:
- Extract only facts explicitly stated by the candidate.
- Never guess or infer missing information.
- Use null for unknown scalar fields and [] for unknown skills.
- experience_years must be a number or null.
- min_pay must be an integer or null.
- start_date must use YYYY-MM-DD or null.
- availability must be full_time, part_time, or null.
- is_adult must be true, false, or null.
- Do not assume someone is an adult from their occupation.
- Return no explanations or markdown.
- The following is the candidate's existing pending profile:
  {json.dumps(existing_profile or {})}
- Use this context to interpret short answers to previously missing fields.
- Extract new facts from the latest message only.
- Do not replace existing values unless the candidate explicitly corrects them.
"""
            },
            {
                "role": "user",
                "content": message
            }
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )

    raw = completion.choices[0].message.content
    extracted = json.loads(raw)

    # Python controls the final schema; ignore unexpected fields.
    profile = {}
    for field, default in PROFILE_FIELDS.items():
        value = extracted.get(field, default)
        profile[field] = value

    # Validate and normalize fields in Python.
    if not isinstance(profile["skills"], list):
        profile["skills"] = []

    if profile["experience_years"] is not None:
        try:
            years = float(profile["experience_years"])
            profile["experience_years"] = (
                years if 0 <= years <= 99 else None
            )
        except (ValueError, TypeError):
            profile["experience_years"] = None

    if profile["min_pay"] is not None:
        try:
            pay = int(profile["min_pay"])
            profile["min_pay"] = pay if pay >= 0 else None
        except (ValueError, TypeError):
            profile["min_pay"] = None

    if profile["start_date"] is not None:
        try:
            date.fromisoformat(profile["start_date"])
        except (ValueError, TypeError):
            profile["start_date"] = None

    if profile["availability"] not in ("full_time", "part_time"):
        profile["availability"] = None

    profile["is_adult"] = explicit_adult_status(message)

    for field in (
        "name", "district", "preferred_job", "language"
    ):
        value = profile[field]
        if not isinstance(value, str) or not value.strip():
            profile[field] = None

    profile["skills"] = [
        skill.strip()
        for skill in profile["skills"]
        if isinstance(skill, str) and skill.strip()
    ]

    return profile
