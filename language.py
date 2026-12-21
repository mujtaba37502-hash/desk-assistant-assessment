"""Deterministic interpretation for the local assistant's supported vocabulary."""

from datetime import date, datetime, timedelta
import re

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
NUMBER_WORDS = dict(zip(("one", "two", "three", "four", "five", "six", "seven", "eight",
                         "nine", "ten", "eleven", "twelve", "thirty", "sixty"),
                        (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 30, 60)))
QUANTITY = r"(\d+|" + "|".join(NUMBER_WORDS) + r"|an?|half an?)"
TIME = r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?m\.?\b"


def clock_time(text):
    match = re.search(TIME, text)
    if match:
        hour, minute, meridiem = match.groups()
        return f"{int(hour) % 12 + (12 if meridiem == 'p' else 0):02d}:{int(minute or 0):02d}"
    match = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if match:
        return f"{int(match[1]):02d}:{match[2]}"
    return None


def meeting_date(text, now, reference=None):
    match = re.search(r"\b\d{4}-\d{2}-\d{2}\b", text)
    if match:
        try:
            return date.fromisoformat(match[0]).isoformat()
        except ValueError:
            raise ValueError("That date is invalid. Try a date such as 2030-04-17.") from None
    if "day after tomorrow" in text:
        return (now.date() + timedelta(days=2)).isoformat()
    if re.search(r"\btomorrow\b", text):
        return (now.date() + timedelta(days=1)).isoformat()
    if re.search(r"\btoday\b", text):
        return now.date().isoformat()
    match = re.search(r"\b(next\s+)?(" + "|".join(WEEKDAYS) + r")\b", text)
    if match:
        offset = (WEEKDAYS.index(match[2]) - now.weekday()) % 7
        return (now.date() + timedelta(days=offset or (7 if match[1] else 0))).isoformat()
    if reference and "next day" in text:
        return (date.fromisoformat(reference) + timedelta(days=1)).isoformat()
    return None


def minutes(text, suffix=""):
    match = re.search(r"\b" + QUANTITY + r"\s*(hours?|hrs?|minutes?|mins?)\b" + suffix, text)
    if not match:
        return None
    amount, unit = match.groups()
    value = int(amount) if amount.isdigit() else NUMBER_WORDS.get(amount, 1)
    if unit.startswith("h"):
        if amount.startswith("half"):
            return 30
        return value * 60
    return value


def is_meeting_request(text):
    return bool(re.search(r"\b(schedule|book|set up|arrange|plan|create)\b.{0,35}\b(meeting|call|sync)\b", text))


def is_policy_question(text):
    return bool(re.search(r"\b(policy|policies|guidelines?|reception|office hours|front desk)\b", text)
                and not is_meeting_request(text))


def start_time(plan, now):
    return datetime.fromisoformat(f"{plan['date']}T{plan['time']}").replace(tzinfo=now.tzinfo)
