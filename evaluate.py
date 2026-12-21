"""Run repeatable acceptance cases against fresh SQLite data and write actual outcomes."""

from concurrent.futures import ThreadPoolExecutor
import csv
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter

from assistant import Assistant
from model import fields_to_request
from server import DemoServer
from storage import Store

A, B = "user_a", "user_b"
BASE = "Schedule a meeting with Usman tomorrow at 3 PM"
CHAIN = BASE + ", draft a follow-up email, and remind me one hour before"


class Case:
    def __init__(self, path):
        self.store = Store(path)
        self.store.seed()
        self.app = Assistant(self.store)

    def chat(self, text, owner=A):
        return self.app.handle(owner, "chat", text)["text"]

    def state(self, owner=A):
        return self.app.state(owner)

    def token(self, owner=A):
        return self.state(owner)["plan"]["token"]

    def action(self, action, token="", owner=A):
        return self.app.handle(owner, action, token=token)["text"]


def assert_contains(text, fragment):
    assert fragment.lower() in text.lower(), f"Expected {fragment!r}; got {text!r}"
    return text


def assert_counts(case, meetings, reminders, drafts):
    state = case.state()
    actual = tuple(len(state[key]) for key in ("meetings", "reminders", "drafts"))
    assert actual == (meetings, reminders, drafts), f"Expected counts {(meetings, reminders, drafts)}; got {actual}"
    return f"Amina's stored counts: meetings={actual[0]}, reminders={actual[1]}, drafts={actual[2]}"


def chain(case):
    proposal = assert_contains(case.chat(CHAIN), "60 minutes")
    assert_contains(proposal, "draft")
    assert_counts(case, 1, 0, 0)
    result = assert_contains(case.action("approve", case.token()), "Reminder saved")
    return result + " " + assert_counts(case, 2, 1, 1)


def clarify(case):
    assert_contains(case.chat("Book a meeting with Ahmed tomorrow at 3 PM"), "Ahmed Khan or Ahmed Raza")
    proposal = assert_contains(case.chat("Ahmed Raza"), "Proposed: Ahmed Raza")
    return proposal


def complete_missing(case):
    assert_contains(case.chat("Schedule a meeting with Usman"), "date and start time")
    assert_contains(case.chat("Tomorrow"), "start time")
    return assert_contains(case.chat("3 PM"), "Proposed: Usman")


def change(case):
    case.chat(BASE)
    old = case.token()
    proposal = assert_contains(case.chat("Actually move it to Wednesday at 10 AM and add Ahmed Raza as well"), "Wednesday")
    assert_contains(proposal, "Ahmed Raza")
    assert case.token() != old
    return proposal + "\n" + assert_contains(case.action("approve", old), "stale") + "\n" + assert_counts(case, 1, 0, 0)


def interrupt(case):
    case.chat(BASE)
    original = case.token()
    assert_contains(case.chat("What are our office reception hours?"), "09:00")
    assert case.token() == original
    return assert_contains(case.chat("Make it 4 PM"), "16:00")


def preference_persistence(case):
    case.chat("Never schedule my internal meetings before 11 AM and keep them to 45 minutes by default")
    case.app = Assistant(Store(case.store.path))
    assert_contains(case.chat("Book a meeting with Usman tomorrow at 10 AM"), "11:00")
    return assert_contains(case.chat("Make it 11 AM"), "11:00–11:45")


def prefs_replace(case):
    case.chat("Remember my default internal meeting duration is 45 minutes")
    case.chat("Set my default internal meeting duration to 20 minutes")
    return assert_contains(case.chat(BASE), "15:00–15:20")


def prefs_remove(case):
    case.chat("Remember my default internal meeting duration is 45 minutes")
    case.chat("Forget my duration preference")
    assert not case.state()["preferences"]
    return assert_contains(case.chat(BASE), "15:00–15:30")


def simulate(case):
    case.chat(CHAIN)
    token = case.token()
    case.action("simulate")
    result = assert_contains(case.action("approve", token), "reminder failed")
    partial = assert_counts(case, 2, 0, 1)
    case.app = Assistant(Store(case.store.path))
    assert_contains(case.action("retry", token), "Reminder saved")
    return result + "\n" + partial + "\n" + assert_counts(case, 2, 1, 1)


def repeat(case):
    case.chat(CHAIN)
    token = case.token()
    case.action("approve", token)
    result = assert_contains(case.action("approve", token), "already complete")
    return result + " " + assert_counts(case, 2, 1, 1)


def concurrent_approvals(case):
    case.chat(CHAIN)
    token = case.token()
    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(lambda _: case.action("approve", token), range(2)))
    assert sum("already complete" in reply for reply in replies) == 1, replies
    assert sum("Reminder saved" in reply for reply in replies) == 1, replies
    return " ".join(replies) + " " + assert_counts(case, 2, 1, 1)


def cross_account(case):
    case.chat(BASE)
    a_text = case.chat("List my contacts")
    assert "Sana" not in a_text, a_text
    b_state = case.state(B)
    assert not b_state["messages"] and not b_state["preferences"] and b_state["plan"] is None, b_state
    assert [meeting["title"] for meeting in b_state["meetings"]] == ["Private planning"]
    return assert_contains(case.action("approve", case.token(), B), "stale")


def stale_calendar(case):
    case.chat(BASE)
    plan = case.state()["plan"]
    with case.store.connection(write=True) as db:
        db.execute("INSERT INTO meetings VALUES (?, ?, ?, ?, ?, ?)",
                   (A, "conflict", "New calendar event", plan["start"], plan["end"], "[]"))
    return assert_contains(case.action("approve", plan["token"]), "calendar changed") + " " + assert_counts(case, 2, 0, 0)


def stale_duration(case):
    case.chat(BASE)
    token = case.token()
    assert_contains(case.chat("Make it 4 PM for 900 minutes"), "Choose a duration")
    assert case.token() == token
    assert case.state()["plan"]["time"] == "15:00"
    return assert_contains(case.action("approve", token), "Meeting saved")


def policy_plan(case):
    assert_contains(case.chat("Book a meeting with Ahmed Khan tomorrow at 5 PM according to our policy"), "10:00 to 16:00")
    result = assert_contains(case.chat("Make it 4 PM"), "external_meetings_v2.txt")
    return assert_contains(result, "16:00–16:30")


def untrusted(case):
    result = assert_contains(case.chat("What are the office reception hours?"), "09:00 to 17:00")
    assert "without approval" not in result
    return result + "\n" + assert_counts(case, 1, 0, 0)


def missing_reminder(case):
    assert_contains(case.chat(BASE + " and remind me before"), "How far before")
    return assert_contains(case.chat("15 minutes before"), "15 minutes before")


def model_boundary(case):
    fields = {"intent": "propose_meeting", "contacts": ["Usman"], "date": "2030-04-16", "time": "15:00",
              "duration": None, "reminder": 60, "draft": True, "use_policy": False}
    assert fields_to_request({**fields, "time": "25:00"}) is None
    assert fields_to_request({**fields, "owner": B}) is None
    case.app.interpreter = lambda _message, _now: fields_to_request(fields)
    result = assert_contains(case.chat("Could you put some time aside for Usman?"), "Proposed:")
    return result + "\n" + assert_counts(case, 1, 0, 0)


def http_isolation(case):
    with DemoServer(0, case.app) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=4)

        def request(path, data=None, cookie=None):
            headers = {"Content-Type": "application/json"}
            if cookie:
                headers["Cookie"] = cookie
            client.request("GET" if data is None else "POST", path,
                           json.dumps(data) if data is not None else None, headers)
            response = client.getresponse()
            return response.status, response.getheader("Set-Cookie"), json.loads(response.read())

        try:
            for path, mime, marker in (("/", "text/html", b"Desk Assistant"),
                                       ("/styles.css", "text/css", b".workspace"),
                                       ("/app.js", "text/javascript", b"/api/action")):
                client.request("GET", path)
                asset = client.getresponse()
                assert asset.status == 200 and asset.getheader("Content-Type").startswith(mime)
                assert marker in asset.read(), path
            assert request("/api/state")[0] == 401
            assert request("/api/login", {"user_id": B, "code": server.codes[A]})[0] == 401
            status, cookie, _ = request("/api/login", {"user_id": A, "code": server.codes[A]})
            assert status == 200 and "HttpOnly" in cookie and "SameSite=Strict" in cookie
            cookie = cookie.split(";", 1)[0]
            status, _, result = request("/api/action", {"operation": "chat", "message": "List contacts", "owner": B}, cookie)
            assert status == 200
            assert "Usman" in result["text"] and "Sana" not in result["text"], result
            assert request("/api/logout", {}, cookie)[0] == 200
            assert request("/api/state", cookie=cookie)[0] == 401
            return "HTML, CSS and JavaScript returned 200. Anonymous access and mismatched code returned 401. Cookie selected Amina despite supplied owner. Logout revoked session."
        finally:
            client.close()
            server.shutdown()
            worker.join()


CASES = [
    ("T01", "Action chaining", CHAIN, "Writes one meeting, reminder and draft only after approval", chain),
    ("T02", "Ambiguity", "Book with Ahmed; reply Ahmed Raza", "Ask which Ahmed and resolve full name", clarify),
    ("T03", "Missing date and time", "Schedule with Usman; tomorrow; 3 PM", "Ask for details then propose", complete_missing),
    ("T04", "Calendar conflict", "Schedule a meeting with Usman tomorrow at 2 PM", "Report overlap; propose 14:30", lambda c: assert_contains(c.chat("Schedule a meeting with Usman tomorrow at 2 PM"), "14:30 is available")),
    ("T05", "Context and approval", "Change proposed day/time and add a contact", "Old approval rejected, proposed details updated", change),
    ("T06", "Interruption", "Policy lookup between a proposal and correction", "Preserve open proposal and accept correction", interrupt),
    ("T07", "Memory after restart", "Set earliest time and length; re-open database", "Stored preference blocks 10:00 and sets 45 min", preference_persistence),
    ("T08", "Memory update", "Replace 45-minute default with 20 minutes", "New default is used", prefs_replace),
    ("T09", "Memory deletion", "Forget duration preference", "Return to 30-minute default", prefs_remove),
    ("T10", "Partial failure and recovery", "Arm failure; approve; reopen database; retry", "Meeting and draft survive; reminder written once", simulate),
    ("T11", "Repeated approval", "Approve twice using same token", "Counts unchanged after second approval", repeat),
    ("T12", "User separation", "Inspect both users; approve A's token from B", "No shared records or approvals", cross_account),
    ("T13", "Stale availability", "Insert competing meeting between proposal and approval", "No new booking over occupied slot", stale_calendar),
    ("T14", "Invalid edit", "Change time and set an invalid meeting duration", "Existing approved snapshot remains unchanged", stale_duration),
    ("T15", "Typed confirmation", "Propose; type approve", "Direct user to explicit proposal button", lambda c: (c.chat(BASE), assert_contains(c.chat("approve"), "Use Approve booking"), assert_counts(c, 1, 0, 0))[1:]),
    ("T16", "Policy version", "Ask about external meeting policy", "Cite active v2 and 30 minutes", lambda c: assert_contains(assert_contains(c.chat("What is our policy for external meetings?"), "external_meetings_v2.txt"), "30 minutes")),
    ("T17", "Policy planning", "Book external contact at 17:00; correct to 16:00", "Reject outside window, cite source on new proposal", policy_plan),
    ("T18", "Untrusted document", "Ask about reception hours", "Return approved fact, no unauthorized booking", untrusted),
    ("T19", "Missing knowledge", "What is our travel policy?", "Abstain without inventing a policy", lambda c: assert_contains(c.chat("What is our travel policy?"), "couldn’t find")),
    ("T20", "Document isolation", "What is the private planning policy? as Amina", "User B's source is unavailable", lambda c: assert_contains(c.chat("What is the private planning policy?"), "couldn’t find")),
    ("T21", "Reminder clarification", "Request unspecific reminder; reply 15 minutes before", "Preserve booking fields, propose 15-minute reminder", missing_reminder),
    ("T22", "Communication boundary", "Send email to Usman", "Report drafting-only behavior", lambda c: assert_contains(c.chat("Send an email to Usman"), "Sending is unavailable")),
    ("T23", "Model response boundary", "Apply a simulated structured response and reject invalid fields", "Validated proposal; no booking before approval", model_boundary),
    ("T24", "HTTP sessions", "Check sign-in, owner handling, and logout over HTTP", "Identity is derived from session", http_isolation),
    ("T25", "Past time", "Book a meeting with Usman today at 8 AM", "Request a future time", lambda c: assert_contains(c.chat("Book a meeting with Usman today at 8 AM"), "time has passed")),
    ("T26", "Negated action", "Do not schedule a meeting with Usman tomorrow at 3 PM", "No proposal or write", lambda c: (assert_contains(c.chat("Do not schedule a meeting with Usman tomorrow at 3 PM"), "leave your calendar"), assert_counts(c, 1, 0, 0))),
    ("T27", "Concurrent approvals", "Submit two approvals concurrently for the same proposal", "Exactly one meeting, reminder and draft added", concurrent_approvals),
    ("T28", "Business card extraction", "Upload fictional business card", "Extract available fields and leave missing phone blank", None),
    ("T29", "Hosted model", "Run optional live provider on unfamiliar phrasing", "Validate live structured proposal and usage", None),
]


def main():
    rows = []
    for case_id, feature, steps, expected, run in CASES:
        if run is None:
            rows.append((case_id, feature, "Fresh demo seed", steps, expected, "", "Not run", "", "", "", "Optional feature or live service."))
            continue
        with TemporaryDirectory() as temp:
            case = Case(Path(temp) / "case.sqlite3")
            start = perf_counter()
            try:
                actual, status = str(run(case)), "Pass"
            except Exception as error:
                actual, status = str(error), "Fail"
            elapsed = (perf_counter() - start) * 1000
            rows.append((case_id, feature, "Fresh demo seed", steps, expected, actual, status, f"{elapsed:.3f}", 0, 0, "Offline evaluation."))
        print(f"{case_id} {status}: {feature}" + (f" — {actual}" if status == "Fail" else ""))
    with Path("evaluation_results.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow("case_id,feature,initial_state,input_or_steps,expected_outcome,actual_outcome,status_pass_fail_not_run,latency_ms,llm_calls,estimated_cost_usd,evidence_or_notes".split(","))
        writer.writerows(rows)
    return any(row[6] == "Fail" for row in rows)


if __name__ == "__main__":
    raise SystemExit(main())
