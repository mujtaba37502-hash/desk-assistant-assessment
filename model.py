"""Optional OpenAI request interpretation. This module cannot call application tools."""

from datetime import date, time
import json
import logging
import re
from urllib.request import Request, urlopen

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "intent": {"type": "string", "enum": ["propose_meeting", "unsupported"]},
        "contacts": {"type": "array", "items": {"type": "string"}},
        "date": {"type": ["string", "null"]},
        "time": {"type": ["string", "null"]},
        "duration": {"type": ["integer", "null"]},
        "reminder": {"type": ["integer", "null"]},
        "draft": {"type": "boolean"},
        "use_policy": {"type": "boolean"},
    },
}
SCHEMA["required"] = list(SCHEMA["properties"])
INSTRUCTIONS = (
    "Extract a request for a new meeting proposal. Only extract details explicitly supplied. "
    "Resolve relative dates against the provided local reference date. Use YYYY-MM-DD and 24-hour HH:MM. "
    "Leave missing or ambiguous date, time, duration and reminder fields null. Preserve contact names. "
    "Use minutes for duration and for reminder offsets before the meeting. Mark draft true only when requested. "
    "Use unsupported for negated meetings, approval, edits of existing plans, sending a message, "
    "or any other intent. You have no tools and cannot authorize anything."
)


def fields_to_request(fields):
    if not isinstance(fields, dict) or fields.keys() != SCHEMA["properties"].keys():
        return None
    if fields["intent"] != "propose_meeting":
        return None
    contacts = fields["contacts"]
    if not isinstance(contacts, list) or len(contacts) > 8 or not all(
        isinstance(name, str) and re.fullmatch(r"[\w][\w .@'-]{0,79}", name) for name in contacts
    ):
        return None
    if any(type(fields[key]) is not bool for key in ("draft", "use_policy")):
        return None
    for key, minimum, maximum in (("duration", 5, 480), ("reminder", 1, 10080)):
        value = fields[key]
        if value is not None and (type(value) is not int or not minimum <= value <= maximum):
            return None
    day, clock = fields["date"], fields["time"]
    try:
        if day is not None and date.fromisoformat(day).isoformat() != day:
            return None
        if clock is not None and time.fromisoformat(clock).strftime("%H:%M") != clock:
            return None
    except (TypeError, ValueError):
        return None
    parts = ["Schedule a meeting"]
    if contacts:
        parts.append("with " + " and ".join(contacts))
    if day:
        parts.append("on " + day)
    if clock:
        parts.append("at " + clock)
    if fields["duration"]:
        parts.append(f"for {fields['duration']} minutes")
    if fields["use_policy"]:
        parts.append("according to policy")
    if fields["draft"]:
        parts.append("and draft a follow-up email")
    if fields["reminder"]:
        parts.append(f"and remind me {fields['reminder']} minutes before")
    return " ".join(parts)


class OpenAIInterpreter:
    def __init__(self, api_key, model):
        self.api_key = api_key
        self.model = model

    def __call__(self, message, now):
        body = {
            "model": self.model,
            "store": False,
            "instructions": f"{INSTRUCTIONS}\nLocal reference time: {now.isoformat()}",
            "input": message,
            "text": {"format": {"type": "json_schema", "name": "meeting_request", "strict": True, "schema": SCHEMA}},
        }
        request = Request("https://api.openai.com/v1/responses", method="POST", data=json.dumps(body).encode(), headers={
            "Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
        })
        try:
            with urlopen(request, timeout=12) as response:
                result = json.load(response)
            if result.get("status") != "completed":
                return None
            return next((fields_to_request(json.loads(part["text"]))
                         for item in result["output"] if item["type"] == "message"
                         for part in item["content"] if part["type"] == "output_text"), None)
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
            logging.warning("Optional meeting interpretation unavailable (%s).", type(error).__name__)
            return None
