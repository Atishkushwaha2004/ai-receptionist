from .config import load_env, report_env

load_env()  # must run before the app modules read os.getenv

import logging  # noqa: E402
import os  # noqa: E402
import secrets  # noqa: E402
import time  # noqa: E402
from collections import defaultdict, deque  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Literal  # noqa: E402

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response, status  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.security import HTTPBasic, HTTPBasicCredentials  # noqa: E402
from pydantic import BaseModel, Field, field_validator  # noqa: E402

from . import services  # noqa: E402
from .ai import get_ai_response  # noqa: E402
from .database import create_table, describe_database, get_setting, set_setting, using_postgres  # noqa: E402
from .notifications import notify_if_confirmed  # noqa: E402
from .reminders import start_scheduler, stop_scheduler  # noqa: E402
from .utils import AppointmentError, normalize_date, normalize_phone, normalize_time  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("twilio.http_client").setLevel(logging.WARNING)  # it logs every request in detail
logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


REQUIRED_ENV = {
    "GROQ_API_KEY": "the chat will not work",
    "ADMIN_USERNAME": "admin pages will stay locked (503)",
    "ADMIN_PASSWORD": "admin pages will stay locked (503)",
    "TWILIO_ACCOUNT_SID": "SMS will not work",
    "TWILIO_AUTH_TOKEN": "SMS will not work",
    "TWILIO_PHONE_NUMBER": "SMS will not work",
}


def check_config():
    """Tell the developer at startup which .env values are missing (names only, never values)."""
    report_env()
    logger.info("Database: %s", describe_database())
    if os.getenv("RENDER") and not using_postgres():
        logger.warning(
            "Running on Render with a local SQLite file: appointments are LOST on every restart/redeploy. "
            "Set DATABASE_URL to your Neon connection string."
        )
    for key, effect in REQUIRED_ENV.items():
        if not os.getenv(key):
            logger.warning("%s is missing or empty in .env -> %s", key, effect)


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_config()
    create_table()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(
    title="AI Receptionist",
    description="AI-powered receptionist and appointment management system",
    version="1.1.0",
    lifespan=lifespan,
)

# CORS_ORIGINS=https://mysite.com,https://other.com  (default "*" is fine for local testing only)
origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- security helpers ----------

security = HTTPBasic()


def require_admin(credentials: HTTPBasicCredentials = Depends(security)):
    expected_user = os.getenv("ADMIN_USERNAME")
    expected_pass = os.getenv("ADMIN_PASSWORD")
    if not expected_user or not expected_pass:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Admin login is not configured: set ADMIN_USERNAME and ADMIN_PASSWORD in .env and restart the server",
        )

    user_ok = secrets.compare_digest(credentials.username.encode(), expected_user.encode())
    pass_ok = secrets.compare_digest(credentials.password.encode(), expected_pass.encode())
    if not (user_ok and pass_ok):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid admin credentials",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


admin_only = [Depends(require_admin)]


class RateLimiter:
    """Tiny per-IP limiter (in memory). Protects your Groq/Twilio bill from spam."""

    def __init__(self, limit, window=60):
        self.limit, self.window = limit, window
        self.hits = defaultdict(deque)

    def __call__(self, request: Request):
        ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        queue = self.hits[ip]
        while queue and now - queue[0] > self.window:
            queue.popleft()
        if len(queue) >= self.limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please wait a minute.")
        queue.append(now)


chat_limiter = RateLimiter(int(os.getenv("CHAT_RATE_LIMIT", "20")))
booking_limiter = RateLimiter(int(os.getenv("BOOKING_RATE_LIMIT", "10")))

HTTP_CODES = {"not_found": 404, "conflict": 409, "forbidden": 403, "invalid": 400}


def http_error(error: AppointmentError):
    return HTTPException(HTTP_CODES.get(error.code, 400), str(error))


def page(name: str):
    path = FRONTEND_DIR / name
    if not path.exists():
        raise HTTPException(404, f"{name} not found in the frontend folder")
    return FileResponse(path)


# ---------- models ----------

class AppointmentBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str
    date: str
    time: str
    purpose: str = Field(min_length=1, max_length=300)

    @field_validator("name", "purpose")
    @classmethod
    def not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value):
        return normalize_phone(value)

    @field_validator("date")
    @classmethod
    def clean_date(cls, value):
        return normalize_date(value)

    @field_validator("time")
    @classmethod
    def clean_time(cls, value):
        return normalize_time(value)


class AppointmentCreate(AppointmentBase):
    pass


class AppointmentUpdate(AppointmentBase):
    status: Literal["pending", "confirmed", "cancelled", "completed"] = "pending"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    language: str = Field(default="English", max_length=30, pattern=r"^[A-Za-z ]+$")
    session_id: str = Field(default="default", max_length=100, pattern=r"^[\w\-]+$")


# ---------- public ----------

@app.get("/")
def home():
    return {"message": "AI Receptionist API is running!"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)  # no icon, but no more 404 noise in the log


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "AI Receptionist API"}


@app.get("/receptionist")
def receptionist_page():
    """Customer chat page, served by the API itself (no CORS / hardcoded URL needed)."""
    return page("index.html")


@app.post("/chat", dependencies=[Depends(chat_limiter)])
def chat(request: ChatRequest):
    return {"response": get_ai_response(request.message, request.language, request.session_id)}


@app.post("/appointments", dependencies=[Depends(booking_limiter)])
def create_appointment(appointment: AppointmentCreate):
    try:
        created = services.create_appointment(
            appointment.name, appointment.phone, appointment.date, appointment.time, appointment.purpose
        )
    except AppointmentError as error:
        raise http_error(error)
    return {
        "message": "Appointment created successfully",
        "appointment_id": created["id"],
        "appointment": created,
    }


# ---------- admin: appointments (login required) ----------

@app.get("/appointments", dependencies=admin_only)
def get_appointments():
    appointments = services.list_appointments("id DESC")
    return {"count": len(appointments), "appointments": appointments}


@app.get("/appointments/{appointment_id}", dependencies=admin_only)
def get_appointment(appointment_id: int):
    try:
        return {"appointment": services.get_appointment(appointment_id)}
    except AppointmentError as error:
        raise http_error(error)


@app.put("/appointments/{appointment_id}", dependencies=admin_only)
def update_appointment(appointment_id: int, appointment: AppointmentUpdate, background: BackgroundTasks):
    try:
        updated = services.update_appointment(appointment_id, **appointment.model_dump())
    except AppointmentError as error:
        raise http_error(error)
    background.add_task(notify_if_confirmed, updated)  # SMS only if it just became "confirmed"
    return {"message": "Appointment updated successfully", "appointment_id": appointment_id, "appointment": updated}


@app.delete("/appointments/{appointment_id}", dependencies=admin_only)
def delete_appointment(appointment_id: int):
    try:
        services.delete_appointment(appointment_id)
    except AppointmentError as error:
        raise http_error(error)
    return {"message": "Appointment deleted successfully", "appointment_id": appointment_id}


@app.get("/admin/appointments", dependencies=admin_only)
def admin_appointments():
    return {"appointments": services.list_appointments("slot")}


@app.get("/admin/stats", dependencies=admin_only)
def admin_stats():
    return services.stats()


@app.put("/admin/appointments/{appointment_id}/status", dependencies=admin_only)
def update_appointment_status(
    appointment_id: int,
    background: BackgroundTasks,
    new_status: str = Query(..., alias="status"),
):
    # `new_status` (not `status`) so it no longer hides fastapi's `status` module.
    # Keeps the {success, error} reply the admin page already expects.
    try:
        updated = services.update_status(appointment_id, new_status)
    except AppointmentError as error:
        return {"success": False, "error": str(error)}
    background.add_task(notify_if_confirmed, updated)  # runs after the response, never blocks the admin page
    return {
        "success": True,
        "appointment_id": appointment_id,
        "status": updated["status"],
        "sms_queued": updated["status"] == "confirmed" and updated["previous_status"] != "confirmed",
    }


# ---------- admin: settings ----------

@app.get("/admin/settings/reminder", dependencies=admin_only)
def get_reminder_settings():
    try:
        hours = int(get_setting("reminder_hours", "24"))
    except (TypeError, ValueError):
        hours = 24
    return {"success": True, "reminder_hours": hours}


@app.put("/admin/settings/reminder", dependencies=admin_only)
def update_reminder_settings(reminder_hours: int):
    if not 1 <= reminder_hours <= 168:
        raise HTTPException(400, "reminder_hours must be between 1 and 168")
    set_setting("reminder_hours", reminder_hours)
    return {"success": True, "reminder_hours": reminder_hours}


# ---------- admin: pages ----------

@app.get("/admin", dependencies=admin_only)
def admin_dashboard():
    return page("admin.html")


@app.get("/calendar", dependencies=admin_only)
def calendar_page():
    return page("calendar.html")


@app.get("/analytics", dependencies=admin_only)
def analytics_page():
    return page("analytics.html")
