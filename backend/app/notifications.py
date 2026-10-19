import logging
import os
from functools import lru_cache

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from .utils import normalize_phone

logger = logging.getLogger(__name__)

# Twilio TRIAL accounts may only send their predefined templates (body must be the template NAME,
# e.g. "sms_appointment_reminders"). After upgrading, any text is allowed.
# This module sends the real text first; if Twilio answers "trial: templates only" (error 572006)
# it switches to the template for the rest of this server run.
TRIAL_ERROR_CODE = 572006
_trial_mode = False


@lru_cache(maxsize=1)
def _client():
    sid = os.getenv("TWILIO_ACCOUNT_SID")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    if not sid or not token:
        raise RuntimeError("Twilio credentials are missing in .env")
    return Client(sid, token)


def _is_trial_template_error(error):
    return getattr(error, "code", None) == TRIAL_ERROR_CODE or "predefined SMS templates" in str(error)


def send_sms(to, message):
    global _trial_mode

    from_number = os.getenv("TWILIO_PHONE_NUMBER")
    if not from_number:
        raise RuntimeError("TWILIO_PHONE_NUMBER is missing in .env")

    to = normalize_phone(to)
    template = os.getenv("TWILIO_TRIAL_TEMPLATE", "sms_appointment_reminders")

    def create(body):
        return _client().messages.create(body=body, from_=from_number, to=to)

    try:
        sms = create(template if _trial_mode else message)
    except TwilioRestException as error:
        if _trial_mode or not _is_trial_template_error(error):
            raise
        _trial_mode = True
        logger.warning(
            "Twilio TRIAL account detected: only predefined templates can be sent. "
            "Sending '%s' instead of the real text. Upgrade the Twilio account and restart "
            "the server to send real messages.",
            template,
        )
        sms = create(template)

    logger.info("SMS queued: %s", sms.sid)
    return {"success": True, "message_sid": sms.sid, "trial_template": _trial_mode}


def notify_if_confirmed(appointment):
    """Background task: SMS the customer when an appointment has JUST become 'confirmed'.
    Never raises: a failed SMS must not break the admin's status change."""
    if appointment.get("status") != "confirmed" or appointment.get("previous_status") == "confirmed":
        return
    message = (
        f"Hi {appointment['name']}, your appointment (ID: {appointment['id']}) on "
        f"{appointment['date']} at {appointment['time']} is confirmed. See you then!"
    )
    try:
        send_sms(appointment["phone"], message)
        logger.info("Confirmation SMS sent for appointment %s", appointment["id"])
    except Exception as error:
        # e.g. Twilio trial: number not verified. One short line, no traceback.
        logger.warning("Confirmation SMS failed for appointment %s: %s",
                       appointment["id"], getattr(error, "msg", None) or error)
