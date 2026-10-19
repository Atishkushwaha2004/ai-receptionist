"""AI chat layer: talks to Groq (OpenAI-compatible API) and runs the booking tools.
All booking rules live in services.py, this file is only glue."""
import json
import logging
import os
import threading
from collections import OrderedDict
from functools import lru_cache

from dotenv import load_dotenv
from openai import BadRequestError, OpenAI

from . import services
from .notifications import send_sms
from .utils import AppointmentError, get_time_slots, now_local

load_dotenv(override=True)

logger = logging.getLogger(__name__)

MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
MAX_TOOL_ROUNDS = 6      # stop runaway tool loops
MAX_USER_TURNS = 12      # how many of the user's last messages are remembered
MAX_SESSIONS = 500       # oldest idle chats are dropped first

FALLBACK = {
    "English": "Sorry, I'm having trouble right now. Please try again in a moment.",
    "Hinglish": "Sorry, abhi kuch technical problem aa gayi hai. Thodi der baad dobara try karein.",
}


@lru_cache(maxsize=1)
def get_client():
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is missing in .env")
    return OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1", timeout=30, max_retries=2)


def build_system_prompt(language):
    now = now_local()
    return f"""You are a friendly, professional AI receptionist who manages appointments.

Today is {now:%A, %Y-%m-%d} and the current time is {now:%H:%M} (local time).
Reply in {language}. If {language} is Hinglish, write Hindi in Roman (English) letters.
Keep replies short and clear.

Bookable time slots: {", ".join(get_time_slots())}. Never offer any other time.
Always convert what the customer says ("kal", "tomorrow", "next Monday", "3 baje") into a real
date in YYYY-MM-DD and a 24-hour time HH:MM before calling a tool.

BOOKING: collect name, phone number, date, time and purpose (ask for missing details one or two
at a time). Call check_availability first. If the slot is busy, call find_available_slots and
offer alternatives. Before saving, repeat the details and ask the customer to confirm.
Only after a successful save_appointment tell the customer the booking is done and share the
appointment ID. New appointments start as "pending" until the clinic confirms them.

CHECK / CANCEL / RESCHEDULE: you need BOTH the appointment ID and the phone number used while
booking. Never reveal or change an appointment without both. If a tool returns an error, explain
it simply and never pretend the action succeeded.

Never call a tool until you have EVERY required value for it. If something is missing, ask the
customer for it first (for example ask for the date and time before checking availability).

If a tool result shows that the SMS was not sent (sent is false), do NOT claim that an SMS was
sent. Just say the booking/change is saved.

Never invent availability, IDs or confirmations: only trust tool results. Do not discuss other
customers. For anything unrelated to appointments, politely say you can only help with
appointments."""


def _tool(name, description, properties, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


_STR = lambda text: {"type": "string", "description": text}  # noqa: E731
_DATE = _STR("Date as YYYY-MM-DD")
_TIME = _STR("Time as 24-hour HH:MM")
_ID = {"type": "integer", "description": "Appointment ID"}
_PHONE = _STR("Phone number used when booking")

TOOLS = [
    _tool("check_availability", "Check whether one date/time slot is free.",
          {"date": _DATE, "time": _TIME}, ["date", "time"]),
    _tool("find_available_slots", "List the free time slots on a date.",
          {"date": _DATE}, ["date"]),
    _tool("save_appointment", "Book an appointment after the customer confirmed the details.",
          {"name": _STR("Customer name"), "phone": _STR("Customer phone number"),
           "date": _DATE, "time": _TIME, "purpose": _STR("Reason for the visit")},
          ["name", "phone", "date", "time", "purpose"]),
    _tool("get_appointment", "Look up an appointment.",
          {"appointment_id": _ID, "phone": _PHONE}, ["appointment_id", "phone"]),
    _tool("cancel_appointment", "Cancel an appointment.",
          {"appointment_id": _ID, "phone": _PHONE}, ["appointment_id", "phone"]),
    _tool("reschedule_appointment", "Move an appointment to a new free slot.",
          {"appointment_id": _ID, "phone": _PHONE, "new_date": _DATE, "new_time": _TIME},
          ["appointment_id", "phone", "new_date", "new_time"]),
]


def _sms(phone, text):
    """SMS is a bonus: a failure must never break the booking itself."""
    try:
        send_sms(phone, text)
        return {"sent": True}
    except Exception:
        logger.exception("SMS failed")
        return {"sent": False}


def run_tool(name, args):
    try:
        if name == "check_availability":
            return services.check_availability(args["date"], args["time"])

        if name == "find_available_slots":
            return services.available_slots(args["date"])

        if name == "save_appointment":
            appt = services.create_appointment(
                args["name"], args["phone"], args["date"], args["time"], args["purpose"]
            )
            sms = _sms(appt["phone"],
                       f"Hi {appt['name']}, your appointment (ID: {appt['id']}) is booked for "
                       f"{appt['date']} at {appt['time']}. Status: pending confirmation.")
            return {"success": True, "appointment": appt, "sms": sms}

        if name == "get_appointment":
            appt = services.get_appointment(int(args["appointment_id"]), args["phone"])
            return {"success": True, "appointment": appt}

        if name == "cancel_appointment":
            appt = services.cancel_appointment(int(args["appointment_id"]), args["phone"])
            sms = _sms(appt["phone"],
                       f"Your appointment (ID: {appt['id']}) on {appt['date']} at {appt['time']} "
                       f"has been cancelled.")
            return {"success": True, "appointment": appt, "sms": sms}

        if name == "reschedule_appointment":
            appt = services.reschedule_appointment(
                int(args["appointment_id"]), args["new_date"], args["new_time"], args["phone"]
            )
            sms = _sms(appt["phone"],
                       f"Your appointment (ID: {appt['id']}) has been moved to "
                       f"{appt['date']} at {appt['time']}.")
            return {"success": True, "appointment": appt, "sms": sms}

        return {"success": False, "error": f"Unknown tool: {name}"}

    except AppointmentError as error:
        return {"success": False, "error": str(error)}
    except (KeyError, TypeError, ValueError) as error:
        return {"success": False, "error": f"Missing or invalid argument: {error}"}
    except Exception:
        logger.exception("Tool %s crashed", name)
        return {"success": False, "error": "Internal error, please try again."}


# ---------- chat sessions (in memory) ----------

class _Session:
    def __init__(self):
        self.messages = []
        self.lock = threading.Lock()  # one message at a time per chat (double-click safe)


_sessions = OrderedDict()
_sessions_lock = threading.Lock()


def _get_session(session_id):
    with _sessions_lock:
        session = _sessions.get(session_id)
        if session is None:
            session = _sessions[session_id] = _Session()
        _sessions.move_to_end(session_id)
        while len(_sessions) > MAX_SESSIONS:
            _sessions.popitem(last=False)
        return session


def _trim(messages):
    """Keep the last N user turns. Cut only at a user message so tool-call pairs never break."""
    user_positions = [i for i, m in enumerate(messages) if m["role"] == "user"]
    if len(user_positions) > MAX_USER_TURNS:
        del messages[: user_positions[-MAX_USER_TURNS]]


def _complete(system, messages):
    """One model call. Groq sometimes rejects the model's own tool call (HTTP 400, tool_use_failed):
    missing arguments, or a tool name like "get_appointment<|channel|>commentary".
    1) try again once (the model is not deterministic, the 2nd attempt usually works)
    2) if it still fails, ask again WITHOUT tools so the model just asks the customer for details."""
    client = get_client()
    for attempt in (1, 2):
        try:
            return client.chat.completions.create(
                model=MODEL, messages=[system, *messages], tools=TOOLS, tool_choice="auto"
            )
        except BadRequestError as error:
            if "tool_use_failed" not in str(error):
                raise
            logger.warning("Groq rejected the model's tool call (attempt %s/2)", attempt)

    retry_system = {
        "role": "system",
        "content": system["content"]
        + "\n\nYour previous tool call was invalid or had missing details. Do NOT call a tool now. "
          "Ask the customer politely for the missing details "
          "(date, time, name, phone number, purpose or appointment ID).",
    }
    return client.chat.completions.create(
        model=MODEL, messages=[retry_system, *messages], tools=TOOLS, tool_choice="none"
    )


def _converse(messages, language):
    system = {"role": "system", "content": build_system_prompt(language)}

    for _ in range(MAX_TOOL_ROUNDS):
        response = _complete(system, messages)
        reply = response.choices[0].message

        if not reply.tool_calls:
            text = (reply.content or "").strip() or FALLBACK.get(language, FALLBACK["English"])
            messages.append({"role": "assistant", "content": text})
            return text

        calls = [
            {
                "id": call.id,
                "type": "function",
                # gpt-oss sometimes returns names like "save_appointment<|channel|>commentary"
                "function": {
                    "name": call.function.name.split("<|channel|>")[0].strip(),
                    "arguments": call.function.arguments or "{}",
                },
            }
            for call in reply.tool_calls
        ]
        messages.append({"role": "assistant", "content": reply.content, "tool_calls": calls})

        for call in calls:
            try:
                args = json.loads(call["function"]["arguments"])
                result = run_tool(call["function"]["name"], args)
            except json.JSONDecodeError:
                result = {"success": False, "error": "Invalid tool arguments"}
            logger.info("tool %s -> success=%s", call["function"]["name"], result.get("success", True))
            messages.append(
                {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)}
            )

    logger.warning("Tool loop limit reached")
    return FALLBACK.get(language, FALLBACK["English"])


def get_ai_response(user_message, language="English", session_id="default"):
    session = _get_session(session_id)
    with session.lock:
        start = len(session.messages)
        session.messages.append({"role": "user", "content": user_message})
        try:
            reply = _converse(session.messages, language)
        except Exception:
            logger.exception("AI request failed")
            del session.messages[start:]  # never leave half-finished tool calls in the history
            return FALLBACK.get(language, FALLBACK["English"])
        _trim(session.messages)
        return reply
