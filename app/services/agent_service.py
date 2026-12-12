
import json
import time

from groq import Groq
from sqlalchemy import text

from app.config import settings
from app.database.connection import engine
from app.security import hash_phone
from app.services.llm_service import extract_profile
from app.services.profile_service import save_draft, confirm_profile
from app.services.matching_service import search_jobs


REQUIRED_FIELDS = [
    "name",
    "skills",
    "experience_years",
    "district",
    "preferred_job",
    "is_adult",
]

FOLLOWUP_QUESTIONS = {
    "name": "What is your name?",
    "skills": "What work skills or tasks can you do?",
    "experience_years": "How many years of experience do you have?",
    "district": "Which district do you live in?",
    "preferred_job": "What type of job are you looking for?",
    "is_adult": "Are you 18 years or older?",
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "save_profile",
            "description": "Extract and save profile details as a pending draft.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_followup",
            "description": "Ask up to three questions about missing profile fields.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
]


def get_pending(phone_hash):
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT draft FROM pending_profiles
                WHERE phone_hash = :h
            """),
            {"h": phone_hash},
        ).mappings().first()

    if not row:
        return None

    draft = row["draft"]
    return json.loads(draft) if isinstance(draft, str) else draft


def merge_profiles(old, new):
    if not old:
        return new

    merged = dict(old)

    for key, value in new.items():
        if key == "skills":
            merged[key] = list(dict.fromkeys(
                (old.get(key) or []) + (value or [])
            ))
        elif value is not None:
            merged[key] = value

    return merged


def missing_fields(profile):
    if not profile:
        return REQUIRED_FIELDS.copy()

    return [
        field for field in REQUIRED_FIELDS
        if (
            profile.get(field) is None
            or (field == "skills" and not profile.get("skills"))
        )
    ]


def log_tool(name, inputs, outputs, latency, error=None):
    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO tool_calls
                    (tool, inputs, outputs, latency_ms, error)
                VALUES (
                    :tool,
                    CAST(:inputs AS jsonb),
                    CAST(:outputs AS jsonb),
                    :latency,
                    :error
                )
            """),
            {
                "tool": name,
                "inputs": json.dumps(inputs),
                "outputs": json.dumps(outputs, default=str),
                "latency": latency,
                "error": error,
            },
        )


def run_tool(name, phone_hash, message, followups_used):
    start = time.perf_counter()
    error = None

    try:
        if name == "save_profile":
            existing = get_pending(phone_hash)
            extracted = extract_profile(message, existing)
            draft = merge_profiles(existing, extracted)

            result = save_draft(phone_hash, draft)
            result["missing_fields"] = missing_fields(draft)

        elif name == "ask_followup":
            existing = get_pending(phone_hash)
            missing = missing_fields(existing)

            remaining = max(0, 3 - followups_used)
            questions = [
                FOLLOWUP_QUESTIONS[field]
                for field in missing
                if field in FOLLOWUP_QUESTIONS
            ][:remaining]

            result = {
                "questions": questions,
                "questions_returned": len(questions),
            }

        else:
            raise ValueError("Unknown tool")

        return result

    except Exception as exc:
        error = str(exc)
        raise

    finally:
        latency = int((time.perf_counter() - start) * 1000)
        # Tool execution is logged below by the caller.


def is_job_search_request(message):
    value = message.strip().lower()
    phrases = (
        "find job", "find jobs", "search job", "search jobs",
        "show jobs", "show me jobs", "looking for work",
        "need a job", "need work", "available jobs",
        "job vacancy", "job vacancies", "??? ?????",
        "????? ?????", "???? ????", "???? ??????",
    )
    return any(phrase in value for phrase in phrases)


def get_confirmed_profile(phone_hash):
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT name, skills, experience_years, district,
                       preferred_job, min_pay, start_date,
                       availability, language, is_adult
                FROM candidates
                WHERE phone_hash = :h
                  AND consent_at IS NOT NULL
                  AND is_adult IS TRUE
            """),
            {"h": phone_hash},
        ).mappings().first()

    return dict(row) if row else None


def process_message(user_id, message, language="en"):
    phone_hash = hash_phone(user_id)
    normalized = message.strip().lower().strip(" .!?")

    # Explicit confirmation is handled by Python, not left to the LLM.
    if normalized in {"yes", "yes confirm", "confirm", "haan", "ha", "ಹೌದು"}:
        draft = get_pending(phone_hash)

        if not draft:
            return {
                "status": "success",
                "reply": "I don't have a pending profile to confirm.",
            }

        if draft.get("is_adult") is False:
            return {
                "status": "success",
                "reply": "You must be 18 or older to register.",
            }

        missing = missing_fields(draft)
        if missing:
            questions = [
                FOLLOWUP_QUESTIONS[field]
                for field in missing[:3]
            ]
            return {
                "status": "needs_information",
                "reply": "\n".join(questions),
                "draft_profile": draft,
            }

        result = confirm_profile(phone_hash)

        return {
            "status": "success",
            "reply": "Your profile has been saved successfully.",
            "needs_confirmation": False,
            "draft_profile": None,
        }

    if normalized in {"change", "edit"}:
        return {
            "status": "needs_information",
            "reply": "What would you like to change in your profile?",
            "draft_profile": get_pending(phone_hash),
        }

    # Job search is allowed only after the candidate confirms their profile.
    if is_job_search_request(message):
        pending = get_pending(phone_hash)

        if pending:
            if pending.get("is_adult") is False:
                return {
                    "status": "needs_information",
                    "reply": "You must be 18 or older to register.",
                }

            missing = missing_fields(pending)
            if missing:
                questions = [
                    FOLLOWUP_QUESTIONS[field]
                    for field in missing[:3]
                ]
                return {
                    "status": "needs_information",
                    "reply": "\\n".join(questions),
                    "draft_profile": pending,
                }

            return {
                "status": "needs_information",
                "reply": "Your profile is not confirmed yet. Please reply yes to confirm it before searching for jobs.",
                "needs_confirmation": True,
                "draft_profile": pending,
            }

        profile = get_confirmed_profile(phone_hash)

        if not profile:
            return {
                "status": "needs_information",
                "reply": "Please complete and confirm your profile before searching for jobs.",
            }

        jobs = search_jobs(profile)

        if not jobs:
            return {
                "status": "success",
                "reply": "I couldn't find matching live jobs right now. Please try again later or update your preferences.",
                "jobs": [],
            }

        return {
            "status": "success",
            "reply": "Here are the best matching jobs I found:",
            "jobs": jobs,
        }

    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not configured")

    client = Groq(api_key=settings.groq_api_key)
    pending = get_pending(phone_hash)

    system_prompt = f"""
You are a helpful rural employment assistant on WhatsApp.

Reply in the user's language: {language}.
Use short, simple sentences.

Current pending profile:
{json.dumps(pending or {}, default=str)}

Rules:
- Never invent candidate information.
- If the user provides profile details, call save_profile.
- After saving, inspect missing_fields returned by the tool.
- If fields are missing, call ask_followup.
- Never ask more than three questions per turn.
- If all required fields are present, read the profile back
  and ask the candidate to reply yes or change.
- Never claim a profile is permanently saved before confirmation.
- Do not call tools unnecessarily for greetings or unrelated messages.
"""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": message},
    ]

    followups_used = 0
    final_reply = None
    draft = pending

    # Bounded tool loop: prevents unlimited model/tool execution.
    for _ in range(4):
        completion = client.chat.completions.create(
            model=settings.groq_model,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
            temperature=0,
        )

        assistant_message = completion.choices[0].message

        if not assistant_message.tool_calls:
            final_reply = assistant_message.content
            break

        messages.append(
            assistant_message.model_dump(exclude_none=True)
        )

        for call in assistant_message.tool_calls:
            tool_name = call.function.name
            started = time.perf_counter()
            error = None

            try:
                result = run_tool(
                    tool_name,
                    phone_hash,
                    message,
                    followups_used,
                )

                if tool_name == "ask_followup":
                    followups_used += result["questions_returned"]

                draft = get_pending(phone_hash)

            except Exception as exc:
                error = str(exc)
                result = {"error": "Tool execution failed"}

            latency = int((time.perf_counter() - started) * 1000)

            try:
                log_tool(
                    tool_name,
                    {},
                    result,
                    latency,
                    error,
                )
            except Exception:
                pass

            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "name": tool_name,
                "content": json.dumps(result, default=str),
            })

    draft = get_pending(phone_hash)
    missing = missing_fields(draft) if draft else []

    if not final_reply:
        final_reply = (
            "I couldn't complete that step. "
            "Please tell me again."
        )

    return {
        "status": "success",
        "reply": final_reply,
        "needs_confirmation": bool(draft and not missing),
        "draft_profile": draft,
        "jobs": [],
    }
