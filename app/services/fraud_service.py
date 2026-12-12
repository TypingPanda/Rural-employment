
"""Week 4 fraud screening: rules + Groq AI + employer trust."""

import json
import re

from app.config import settings
from app.services.groq_client import create_groq_client


UPFRONT_FEE_REASON = "Asks candidate to pay upfront"


def _asks_for_upfront_fee(description: str) -> bool:
    pattern = (
        r"(?:registration|joining|security|training|interview)\s*"
        r"(?:fee|deposit|charge)|pay\s*(?:\u20b9|rs\.?|inr)?\s*"
        r"\d+\s*(?:to|before|for)"
    )
    for match in re.finditer(pattern, description):
        prefix = description[:match.start()]
        suffix = description[match.end():]
        if re.search(r"\b(?:no|without|zero|not)(?:\s+an?)?\s+(?:upfront\s+)?$", prefix):
            continue
        if re.match(r"\s*(?:(?:is|are|was|were)\s+)?(?:not|never)\s+(?:required|charged|needed|payable)\b", suffix):
            continue
        return True
    return False


def rule_score(
    description: str,
    salary: int | None,
    experience_required: float = 0,
) -> tuple[int, list[str]]:
    text_l = (description or "").lower()
    score = 0
    reasons = []

    if _asks_for_upfront_fee(text_l):
        score += 50
        reasons.append(UPFRONT_FEE_REASON)

    if re.search(r"(only|contact).{0,20}(whatsapp|personal)|(gpay|phonepe|paytm|upi)", text_l):
        score += 20
        reasons.append("Personal UPI/phone-only contact")

    # Temporary threshold; tune against labelled listings in Week 5.
    if salary and salary >= 50000 and experience_required == 0:
        score += 30
        reasons.append("Pay far above norm for no experience")

    return min(score, 100), reasons


def ai_score(
    title: str,
    description: str,
    district: str,
    salary: int | None,
    experience_required: float,
    skills_required: list[str],
) -> dict:
    """Return a Groq risk assessment. Never invent listing facts."""

    if not settings.groq_api_key:
        return {
            "score": None,
            "reasons": ["AI assessment unavailable; manual review required"],
            "available": False,
        }

    client = create_groq_client(settings.groq_api_key)

    prompt = {
        "title": title,
        "description": description,
        "district": district,
        "salary": salary,
        "experience_required": experience_required,
        "skills_required": skills_required,
    }

    try:
        completion = client.chat.completions.create(
            model=settings.groq_model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You assess fraud risk in rural employment listings. "
                        "Return JSON only with keys risk_score (integer 0-100) "
                        "and reasons (array of short strings). "
                        "Assess only the supplied listing. Do not invent facts. "
                        "Look for upfront fees, unrealistic pay, vague work, "
                        "misleading claims, suspicious payment instructions, "
                        "and inconsistent job details. "
                        "A normal, specific job with plausible pay should score low. "
                        "Do not treat WhatsApp contact alone as proof of fraud."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(prompt),
                },
            ],
            response_format={"type": "json_object"},
            temperature=0,
        )

        data = json.loads(completion.choices[0].message.content)
        score = int(data["risk_score"])
        reasons = data.get("reasons", [])

        if not 0 <= score <= 100:
            raise ValueError("AI risk score outside 0-100")

        if not isinstance(reasons, list):
            raise ValueError("AI reasons must be a list")

        reasons = [
            str(reason).strip()
            for reason in reasons
            if str(reason).strip()
        ][:5]

        return {
            "score": score,
            "reasons": reasons,
            "available": True,
        }

    except Exception:
        # Fail closed: caller must send this listing for manual review.
        return {
            "score": None,
            "reasons": ["AI assessment failed; manual review required"],
            "available": False,
        }


def employer_trust_risk(
    trust_score: int,
    verification_status: str,
) -> int:
    """Convert employer trust into a 0-100 risk contribution."""

    verification_adjustment = {
        "unverified": 20,
        "otp_verified": 10,
        "document_provided": 5,
        "iti_vouched": 0,
    }.get(verification_status, 20)

    return max(
        0,
        min(100, 100 - trust_score + verification_adjustment),
    )


def combined_risk_score(
    rules: int,
    ai: int,
    trust: int,
) -> int:
    """40% rules + 40% AI + 20% employer trust risk."""

    return round((0.4 * rules) + (0.4 * ai) + (0.2 * trust))


def tier(score: int) -> str:
    return "low" if score <= 30 else "medium" if score <= 60 else "high"


STATUS_FOR_TIER = {
    "low": "live",
    "medium": "needs_info",
    "high": "held",
}
