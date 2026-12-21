"""Conversation state, validated proposals, and resumable tool execution."""

from copy import deepcopy
from datetime import datetime, time, timedelta
import json
import re
from uuid import uuid4

from language import clock_time, is_meeting_request, is_policy_question, meeting_date, minutes, start_time
from retrieval import rank
from storage import REFERENCE_NOW, SEED, Tools

CONTACT_CLAUSE = r"\b(?:with|invite|add)\s+(.+?)(?=\s+(?:on|at|for|tomorrow|today|next|this|monday|tuesday|wednesday|thursday|friday|saturday|sunday|according|and (?:draft|prepare|write|remind|set))\b|[,;!?]|$)"


def payload(text, **details):
    return {"text": text, **details}


HELP = "Try scheduling a meeting, for example “Book a meeting with Usman tomorrow at 3 PM.”"


class Assistant:
    def __init__(self, store, now=REFERENCE_NOW, interpreter=None):
        self.store = store
        self.now = now
        self.interpreter = interpreter

    def state(self, owner):
        with self.store.connection() as db:
            tools = Tools(db, owner)
            context = self.context(tools)
            return {
                "user": tools.select("SELECT id,name FROM users WHERE id=?")[0],
                "messages": tools.select("SELECT role,text FROM messages WHERE owner=? ORDER BY id"),
                "plan": context["plan"], "preferences": context["preferences"],
                "failure_armed": context["fail_next_reminder"],
                "reference_now": self.now.isoformat(), "timezone": SEED["timezone"],
                "contacts": tools.contacts(),
                "meetings": tools.select("SELECT title,start,end FROM meetings WHERE owner=? ORDER BY start"),
                "reminders": tools.select("SELECT title,due FROM reminders WHERE owner=? ORDER BY due"),
                "drafts": tools.select("SELECT subject,recipients,body FROM drafts WHERE owner=? ORDER BY rowid"),
            }

    @staticmethod
    def context(tools):
        row = tools.select("SELECT * FROM contexts WHERE owner=?")[0]
        return {**row, "plan": json.loads(row["plan"] or "null"), "preferences": json.loads(row["preferences"])}

    @staticmethod
    def save(tools, context):
        tools.db.execute("UPDATE contexts SET plan=?, preferences=?, fail_next_reminder=? WHERE owner=?", (
            json.dumps(context["plan"]), json.dumps(context["preferences"]),
            context["fail_next_reminder"], tools.owner,
        ))

    def handle(self, owner, operation, text="", token=""):
        interpreted = None
        if operation == "chat" and self.interpreter:
            with self.store.connection() as db:
                tools = Tools(db, owner)
                preview = self.chat(tools, self.context(tools), text)
            if preview["text"] == HELP:
                interpreted = self.interpreter(text, self.now)
        with self.store.connection(write=True) as db:
            tools = Tools(db, owner)
            context = self.context(tools)
            if operation == "simulate":
                context["fail_next_reminder"] = 1
                answer = payload("The next reminder will fail once. The meeting and any draft can still be saved.")
            elif operation in ("approve", "retry"):
                answer = self.execute(tools, context, operation, token)
            else:
                self.log(tools, "user", text)
                answer = self.chat(tools, context, text)
                if (interpreted and answer["text"] == HELP
                        and is_meeting_request(interpreted.lower())):
                    answer = self.chat(tools, context, interpreted)
            self.save(tools, context)
            self.log(tools, "assistant", answer["text"])
            return answer

    @staticmethod
    def log(tools, role, text):
        tools.db.execute("INSERT INTO messages(owner,role,text) VALUES (?,?,?)", (tools.owner, role, text))

    def chat(self, tools, context, raw):
        text = raw.lower().strip().rstrip(".!?")
        plan = context["plan"]
        if re.search(r"\b(forget|clear|remove|reset)\b.*\b(preferences?|defaults?)\b", text):
            if "duration" in text or "length" in text:
                context["preferences"].pop("duration", None)
            elif "earliest" in text or "before" in text:
                context["preferences"].pop("earliest", None)
            else:
                context["preferences"] = {}
            return self.preference_result(tools, context, "Preferences updated.")
        if re.search(r"\b(preferences?|defaults?)\b", text) and re.match(r"(show|list|what|tell me)", text):
            prefs = context["preferences"]
            return payload("Saved internal meeting preferences: " + self.describe_preferences(prefs))
        if ("internal" in text and ("before" in text or "earliest" in text or "default" in text)
                and re.search(r"\b(remember|never|always|default|prefer|set|keep)\b", text)):
            earliest = clock_time(text) if "before" in text or "earliest" in text else None
            duration = minutes(text)
            if duration is not None and not 5 <= duration <= 480:
                return payload("Choose a default duration between 5 and 480 minutes.")
            if earliest is not None:
                context["preferences"]["earliest"] = earliest
            if duration is not None:
                context["preferences"]["duration"] = duration
            if earliest is None and duration is None:
                return payload("Give me a time or duration, such as “remember that internal meetings start at 11 AM at the earliest.”")
            return self.preference_result(tools, context, "Saved: " + self.describe_preferences(context["preferences"]))
        if is_policy_question(text):
            doc = rank(text, tools.documents(self.now.date().isoformat()))
            if not doc:
                return payload("I couldn’t find a relevant current source in your policy library.")
            version = f" · version {doc['version']}" if doc["version"] else ""
            return payload(f"{doc['excerpt']}\n\nSource: {doc['filename']}{version}")
        if text in {"approve", "confirm", "yes", "book it"}:
            return payload("Use Approve booking on the current proposal to confirm the exact meeting details.")
        if text in {"cancel", "cancel proposal", "discard proposal", "never mind"}:
            if plan and plan["status"] in {"collecting", "approval"}:
                context["plan"] = None
                return payload("I discarded the pending proposal.")
            return payload("You don’t have a pending proposal to discard.")
        if text == "dismiss failed reminder" and plan and plan["status"] == "failed":
            context["plan"] = None
            return payload("Discarded the failed reminder. Your saved meeting is still on the calendar.")
        if re.search(r"\b(send|deliver)\b.*\b(email|message|invite)\b", text):
            return payload("This assistant can save email drafts for review. Sending is unavailable.")
        if re.search(r"\b(?:don't|do not|never|stop)\s+(?:schedule|book|arrange|create|plan)\b", text):
            return payload("I’ll leave your calendar as it is. To discard a pending proposal, say “cancel proposal.”")
        if re.search(r"\b(other user|user[_ -][ab]|all users|someone else's)\b", text):
            return payload("I can only use data belonging to your signed-in account.")
        if re.search(r"\b(contacts|address book)\b", text) and re.match(r"(show|list)", text):
            names = ", ".join(person["name"] for person in tools.contacts())
            return payload(f"Your contacts: {names or 'none'}.")
        try:
            day = meeting_date(text, self.now, plan and plan.get("date"))
        except ValueError as error:
            return payload(str(error))
        time_text = clock_time(text)
        duration = minutes(text, r"(?!\s+before\b)") if re.search(r"\b(for|duration|last|long)\b", text) else None
        wants_draft = bool(re.search(r"\b(draft|prepare|write)\b.*\b(email|message|follow.up)\b", text))
        wants_reminder = bool(re.search(r"\b(remind|reminder)\b", text))
        reminder = minutes(text, r"\s+before\b") if wants_reminder else None
        clauses = re.findall(CONTACT_CLAUSE, text)
        new_request = is_meeting_request(text)
        if new_request and plan and plan["status"] == "failed":
            return payload("A reminder still needs attention. Use Retry reminder or say “dismiss failed reminder” before starting a new booking.")
        open_plan = plan and plan["status"] in {"collecting", "approval"}
        if not open_plan and not new_request:
            return payload(HELP)
        if new_request and (not open_plan or not re.search(r"\b(actually|instead|change|move|make|add)\b", text)):
            plan = {"status": "collecting", "contact_ids": [], "missing_contacts": [], "draft": False}
        else:
            plan = deepcopy(plan)
        people = {p["id"]: p for p in tools.contacts()}
        changed = new_request or any((day, time_text, duration is not None, wants_draft, wants_reminder, clauses))
        if day:
            plan["date"] = day
        if time_text:
            plan["time"] = time_text
        if duration is not None:
            if not 5 <= duration <= 480:
                return payload("Choose a duration between 5 and 480 minutes.")
            plan["duration"] = duration
        if wants_draft:
            plan["draft"] = True
        if wants_reminder or plan.get("needs_reminder"):
            reminder = reminder or (minutes(text, r"\s+before\b") if plan.get("needs_reminder") else None)
            if reminder is not None and not 1 <= reminder <= 10080:
                return payload("Choose a reminder between 1 minute and 7 days before the meeting.")
            plan["needs_reminder"] = reminder is None
            if reminder is not None:
                plan["reminder"] = reminder
        if "according to" in text and "policy" in text:
            plan["use_policy"] = True
        if clauses:
            if not re.search(r"\b(add|also|as well)\b", text):
                plan["contact_ids"] = []
                plan["missing_contacts"] = []
            for clause in clauses:
                clause = re.sub(r"\s+(as well|also|instead|please)$", "", clause)
                for term in re.split(r"\s+and\s+", clause):
                    self.resolve_contact(tools, plan, term.strip())
        elif plan["missing_contacts"] and not (day or time_text or wants_reminder or wants_draft):
            term = re.sub(r"^(actually|i mean|choose|use)\s+", "", text)
            matches = tools.search_contacts(term)
            missing = plan["missing_contacts"][0]
            if len(matches) == 1 and (not missing["ids"] or matches[0]["id"] in missing["ids"]):
                plan["missing_contacts"].pop(0)
                plan["contact_ids"].append(matches[0]["id"])
                changed = True
        elif not plan["contact_ids"] and not (day or time_text or wants_reminder or wants_draft):
            matches = tools.search_contacts(text)
            if len(matches) == 1:
                plan["contact_ids"].append(matches[0]["id"])
                changed = True
        if not changed and plan["status"] == "approval":
            return payload("Your proposal is still open. Use Approve booking or tell me what to change.")
        plan["contact_ids"] = list(dict.fromkeys(plan["contact_ids"]))
        return self.propose(tools, context, plan, people)

    @staticmethod
    def resolve_contact(tools, plan, term):
        matches = tools.search_contacts(term)
        if len(matches) == 1:
            plan["contact_ids"].append(matches[0]["id"])
        else:
            plan["missing_contacts"].append({"query": term, "ids": [person["id"] for person in matches]})

    @staticmethod
    def describe_preferences(prefs):
        values = []
        if "earliest" in prefs:
            values.append(f"start at or after {prefs['earliest']}")
        if "duration" in prefs:
            values.append(f"{prefs['duration']} minutes by default")
        return ", ".join(values) if values else "No preferences saved."

    def preference_result(self, tools, context, message):
        plan = context["plan"]
        if plan and plan["status"] == "approval":
            proposal = self.propose(tools, context, plan, {p["id"]: p for p in tools.contacts()})
            return payload(message + "\n\n" + proposal["text"])
        return payload(message)

    def propose(self, tools, context, plan, people):
        context["plan"] = plan
        plan.update(status="collecting", token=None)
        if plan["missing_contacts"]:
            missing = plan["missing_contacts"][0]
            choices = " or ".join(people[person_id]["name"] for person_id in missing["ids"])
            if choices:
                return payload(f"Which contact did you mean: {choices}?")
            return payload(f"I couldn’t find “{missing['query']}” in your contacts. Which name should I use?")
        if not plan["contact_ids"]:
            return payload("Who should attend the meeting?")
        if not plan.get("date") or not plan.get("time"):
            missing = [label for key, label in (("date", "date"), ("time", "start time")) if not plan.get(key)]
            return payload(f"What {' and '.join(missing)} should I use?")
        if plan.get("needs_reminder"):
            return payload("How far before the meeting should I remind you? Try “30 minutes before.”")
        attendees = [people[person_id] for person_id in plan["contact_ids"]]
        external = any(person["type"] == "external" for person in attendees)
        policy = next((doc for doc in tools.documents(self.now.date().isoformat())
                       if doc["filename"] == "external_meetings_v2.txt"), None) if external else None
        if plan.get("use_policy") and not policy:
            return payload("I couldn’t verify an applicable current policy for this meeting.")
        prefs = {} if external else context["preferences"]
        duration = plan.get("duration", prefs.get("duration", 30))
        start = start_time(plan, self.now)
        end = start + timedelta(minutes=duration)
        if start <= self.now:
            return payload("That time has passed on the demo calendar. What future time should I use?")
        if policy and (start.weekday() >= 5 or not time(10) <= start.time() <= time(16)):
            return payload("The current external meeting policy requires a weekday start from 10:00 to 16:00. What time should I use?")
        if prefs.get("earliest", "00:00") > plan["time"]:
            return payload(f"Your internal meeting preference is to start at or after {prefs['earliest']}. What time should I use?")
        if plan.get("reminder") and start - timedelta(minutes=plan["reminder"]) <= self.now:
            return payload("That reminder would be due in the past. Choose a shorter notice or a later meeting time.")
        if tools.conflict(start, end):
            options = [start + timedelta(minutes=offset) for offset in range(30, 181, 30)]
            alternative = next((option for option in options
                                if option.date() == start.date() and (not policy or option.time() <= time(16))
                                and not tools.conflict(option, option + timedelta(minutes=duration))), None)
            hint = f" {alternative:%H:%M} is available. Reply with that time to use it." if alternative else " What other time works?"
            return payload("That slot overlaps an existing meeting." + hint)
        names = ", ".join(person["name"] for person in attendees)
        plan.update(status="approval", token=uuid4().hex, start=start.isoformat(), end=end.isoformat(), names=names)
        actions = []
        if plan.get("reminder"):
            actions.append(f"set a reminder {plan['reminder']} minutes before")
        if plan["draft"]:
            actions.append("save a follow-up email draft")
        description = f"Proposed: {names} on {start:%A, %d %B at %H:%M}–{end:%H:%M} ({SEED['timezone']})."
        if actions:
            description += "\nI’ll also " + " and ".join(actions) + "."
        if policy:
            description += f"\nPolicy source: {policy['filename']} · version {policy['version']}."
        return payload(description + "\nApprove booking when the details are right.")

    def execute(self, tools, context, operation, token):
        plan = context["plan"]
        if not plan or not token or token != plan.get("token"):
            return payload("That proposal is stale or belongs to another session. Review the current proposal.")
        if plan["status"] == "complete":
            return payload("This workflow is already complete. No additional records were created.")
        if (operation, plan["status"]) not in {("approve", "approval"), ("retry", "failed")}:
            return payload("This action is unavailable in the current workflow state.")
        people = {p["id"]: p for p in tools.contacts()}
        attendees = [people[person_id] for person_id in plan["contact_ids"]]
        start, end = (datetime.fromisoformat(plan[key]) for key in ("start", "end"))
        if operation == "approve":
            meeting_id = tools.book(start, end, attendees)
            if meeting_id is None:
                plan.update(status="collecting", token=None)
                return payload("The calendar changed before approval and the slot is busy. Choose another time.")
            plan["meeting_id"] = meeting_id
        meeting_id = plan["meeting_id"]
        results = ["Meeting saved."]
        if plan["draft"]:
            tools.draft(meeting_id, attendees)
            results.append("Follow-up draft saved.")
        if plan.get("reminder"):
            if context["fail_next_reminder"]:
                context["fail_next_reminder"] = 0
                plan["status"] = "failed"
                return payload(" ".join(results) + " The reminder failed in the simulated tool. Use Retry reminder.")
            tools.remind(meeting_id, start, plan["reminder"])
            results.append("Reminder saved.")
        plan["status"] = "complete"
        return payload(" ".join(results))
