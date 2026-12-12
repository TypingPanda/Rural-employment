
import json
import time

from sqlalchemy import text

from app.config import settings
from app.database.connection import engine
from app.security import hash_phone
from app.services.groq_client import create_groq_client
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

PROFILE_TEXT = {
    "en": {
        "age_question": 'Please reply "I am 18 or older" or "I am under 18".',
        "underage": "You must be 18 or older to register.",
        "no_draft": "I don't have a pending profile to confirm.",
        "saved": "Your profile has been saved successfully.",
        "edit": "What would you like to change in your profile?",
        "review": "Please review your profile:",
        "adult": "18 or older: Yes",
        "instruction": "Reply yes to confirm or change to edit.",
        "labels": ("Name", "Skills", "Experience (years)", "District", "Preferred job",
                   "Minimum pay", "Start date", "Availability", "Language"),
        "availability": {"full_time": "Full-time", "part_time": "Part-time"},
    },
    "hi": {
        "age_question": 'कृपया जवाब दें: "मेरी उम्र 18 साल या उससे अधिक है" या "मेरी उम्र 18 साल से कम है"।',
        "underage": "पंजीकरण के लिए आपकी उम्र कम से कम 18 वर्ष होनी चाहिए।",
        "no_draft": "पुष्टि के लिए कोई प्रोफाइल नहीं है।",
        "saved": "आपकी प्रोफाइल सफलतापूर्वक सहेज ली गई है।",
        "edit": "आप अपनी प्रोफाइल में क्या बदलना चाहते हैं?",
        "review": "कृपया अपनी प्रोफाइल जाँचें:",
        "adult": "18 वर्ष या अधिक: हाँ",
        "instruction": "पुष्टि के लिए हाँ या बदलाव के लिए बदलें लिखें।",
        "labels": ("नाम", "कौशल", "अनुभव (वर्ष)", "जिला", "पसंदीदा काम",
                   "न्यूनतम वेतन", "शुरू करने की तारीख", "उपलब्धता", "भाषा"),
        "availability": {"full_time": "पूर्णकालिक", "part_time": "अंशकालिक"},
    },
    "kn": {
        "age_question": 'ದಯವಿಟ್ಟು ಉತ್ತರಿಸಿ: "ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷ ಅಥವಾ ಹೆಚ್ಚು" ಅಥವಾ "ನನ್ನ ವಯಸ್ಸು 18 ವರ್ಷಕ್ಕಿಂತ ಕಡಿಮೆ".',
        "underage": "ನೋಂದಣಿಗೆ ನಿಮಗೆ ಕನಿಷ್ಠ 18 ವರ್ಷ ವಯಸ್ಸಾಗಿರಬೇಕು.",
        "no_draft": "ದೃಢೀಕರಿಸಲು ಯಾವುದೇ ಪ್ರೊಫೈಲ್ ಇಲ್ಲ.",
        "saved": "ನಿಮ್ಮ ಪ್ರೊಫೈಲ್ ಯಶಸ್ವಿಯಾಗಿ ಉಳಿಸಲಾಗಿದೆ.",
        "edit": "ನಿಮ್ಮ ಪ್ರೊಫೈಲ್‌ನಲ್ಲಿ ಏನನ್ನು ಬದಲಾಯಿಸಲು ಬಯಸುತ್ತೀರಿ?",
        "review": "ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪ್ರೊಫೈಲ್ ಪರಿಶೀಲಿಸಿ:",
        "adult": "18 ವರ್ಷ ಅಥವಾ ಹೆಚ್ಚು: ಹೌದು",
        "instruction": "ದೃಢೀಕರಿಸಲು ಹೌದು ಅಥವಾ ತಿದ್ದುಪಡಿಗೆ ಬದಲಿಸಿ ಎಂದು ಉತ್ತರಿಸಿ.",
        "labels": ("ಹೆಸರು", "ಕೌಶಲ್ಯಗಳು", "ಅನುಭವ (ವರ್ಷಗಳು)", "ಜಿಲ್ಲೆ", "ಆದ್ಯತೆಯ ಕೆಲಸ",
                   "ಕನಿಷ್ಠ ವೇತನ", "ಪ್ರಾರಂಭದ ದಿನಾಂಕ", "ಲಭ್ಯತೆ", "ಭಾಷೆ"),
        "availability": {"full_time": "ಪೂರ್ಣ ಸಮಯ", "part_time": "ಅರೆಕಾಲಿಕ"},
    },
}

PROFILE_FIELDS = (
    "name", "skills", "experience_years", "district", "preferred_job",
    "min_pay", "start_date", "availability", "language",
)


def profile_text(language):
    code = language.strip().lower().replace("_", "-").split("-")[0]
    return PROFILE_TEXT.get(code, PROFILE_TEXT["en"])


def review_profile(draft, text):
    details = []
    for field, label in zip(PROFILE_FIELDS, text["labels"]):
        value = draft.get(field)
        if value is not None and value != []:
            if isinstance(value, list):
                value = ", ".join(value)
            elif field == "availability":
                value = text["availability"].get(value, value)
            details.append(f"{label}: {value}")
    return "\n".join([text["review"], *details, text["adult"], text["instruction"]])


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

            if existing is not None and draft == existing:
                result = {"status": "needs_confirmation", "draft": existing}
            else:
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
    normalized = message.strip().casefold().strip(" .!?।")
    text = profile_text(language)

    # Explicit confirmation is handled by Python, not left to the LLM.
    if normalized in {"yes", "yes confirm", "confirm", "haan", "ha", "ಹೌದು", "हाँ", "हां", "हा"}:
        draft = get_pending(phone_hash)

        if not draft:
            return {
                "status": "success",
                "reply": text["no_draft"],
            }

        if draft.get("is_adult") is False:
            return {
                "status": "success",
                "reply": text["underage"],
            }

        missing = missing_fields(draft)
        if missing:
            if "is_adult" in missing:
                return {
                    "status": "needs_information",
                    "reply": text["age_question"],
                    "draft_profile": draft,
                }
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
            "reply": text["saved"],
            "needs_confirmation": False,
            "draft_profile": None,
        }

    if normalized in {"change", "edit", "बदलें", "बदलिए", "ಬದಲಿಸಿ"}:
        return {
            "status": "needs_information",
            "reply": text["edit"],
            "draft_profile": get_pending(phone_hash),
        }

    # Job search is allowed only after the candidate confirms their profile.
    if is_job_search_request(message):
        pending = get_pending(phone_hash)

        if pending:
            if pending.get("is_adult") is False:
                return {
                    "status": "needs_information",
                    "reply": text["underage"],
                }

            missing = missing_fields(pending)
            if missing:
                if "is_adult" in missing:
                    return {
                        "status": "needs_information",
                        "reply": text["age_question"],
                        "draft_profile": pending,
                    }
                questions = [
                    FOLLOWUP_QUESTIONS[field]
                    for field in missing[:3]
                ]
                return {
                    "status": "needs_information",
                    "reply": "\n".join(questions),
                    "draft_profile": pending,
                }

            return {
                "status": "needs_information",
                "reply": review_profile(pending, text),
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

    client = create_groq_client(settings.groq_api_key)
    pending = get_pending(phone_hash)

    if pending:
        started = time.perf_counter()
        result = run_tool("save_profile", phone_hash, message, 0)
        latency = int((time.perf_counter() - started) * 1000)
        log_tool("save_profile", {}, result, latency)
        pending = get_pending(phone_hash)

    profile_rule = (
        "The latest message has already been processed for profile updates; "
        "do not call save_profile again for this message."
        if pending else
        "If the user provides profile details, call save_profile."
    )

    system_prompt = f"""
You are a helpful rural employment assistant on WhatsApp.

Reply in the user's language: {language}.
Use short, simple sentences.

Current pending profile:
{json.dumps(pending or {}, default=str)}

Rules:
- Never invent candidate information.
- {profile_rule}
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

    ready_for_confirmation = bool(draft and not missing and draft.get("is_adult") is True)
    if ready_for_confirmation:
        final_reply = review_profile(draft, text)
    elif draft and draft.get("is_adult") is False:
        final_reply = text["underage"]
    elif draft and "is_adult" in missing and len(missing) <= 3:
        final_reply = text["age_question"]
    elif not final_reply:
        final_reply = "I couldn't complete that step. Please tell me again."

    return {
        "status": "success",
        "reply": final_reply,
        "needs_confirmation": ready_for_confirmation,
        "draft_profile": draft,
        "jobs": [],
    }
