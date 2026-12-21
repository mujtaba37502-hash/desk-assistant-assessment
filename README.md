# Desk Assistant

A local web assistant for the Axis Cyber Technologies AI Engineering Challenge. It turns a scheduling request into a reviewed proposal, checks calendar availability, and can save a reminder and a follow-up email draft alongside the meeting.

## Run locally

Install Python 3.10 or newer. The offline demo uses the Python standard library and needs no API key.

```powershell
python server.py
```

Open [Desk Assistant](http://127.0.0.1:8000) and sign in with one of the demo codes printed in the terminal. Each restart issues new codes and retains saved user data in `data/desk.sqlite3`. To test the other user, sign out or use a private browser window. The fixture clock is Monday, 15 April 2030 at 09:00 in Asia/Karachi, so “tomorrow” is reproducible.

Start with:

> Schedule a meeting with Ahmed tomorrow at 2 PM, draft a follow-up email, and remind me one hour before.

Choose **Ahmed Raza**, then accept a different time by typing **2:30 PM**. Check the proposal and choose **Approve booking**. Open the saved records to see the calendar event, reminder, and draft. To see recovery, arm **Fail next reminder** before approving and choose **Retry reminder** after the simulated failure.

To restore fictional data, stop the running server first:

```powershell
python server.py --reset
python server.py
```

Use `--port` if port 8000 is occupied, or `--db` to run a separate database. The server binds to the loopback interface.

## Verification

```powershell
python evaluate.py
python benchmark_retrieval.py
```

These commands regenerate [evaluation_results.csv](evaluation_results.csv) and [retrieval_benchmark.csv](retrieval_benchmark.csv). Each acceptance case starts from a fresh fixture database. The main evaluation runs offline. The hosted-model test is marked **Not run** until it has been exercised with a real provider.

## Optional model interpretation

The deterministic parser runs first. If it cannot interpret a standalone request, an opt-in OpenAI integration can extract a new meeting proposal using a strict schema. Configure `OPENAI_API_KEY` and `OPENAI_MODEL` in the environment and run `python server.py --llm`. Choose a model with Responses API Structured Outputs support. This mode sends the unmatched message and the fixed reference time to the provider, can incur [API charges](https://openai.com/api/pricing/), and is intended for synthetic inputs.

The model receives no database data, session identifiers, document content, or application tools. Its response is validated locally and can produce a proposal only. Approval, permissions, availability and storage remain in application code.

## Implementation status

| Feature | Status | Coverage |
|---|---|---|
| 1. Request understanding | Partial | Scheduling, compound meeting requests, contact queries, preferences and policy questions. Standalone drafts and reminders are outside the supported grammar. The hosted interpreter has been tested with a simulated response. |
| 2. Conversational context | Complete for pre-booking workflow | Clarification, corrections, additional attendees and interruptions. A user can revise one pending booking at a time. |
| 3. Persistent memory | Complete for internal scheduling | Per-account defaults for earliest start and duration. Supports showing, replacing and removing preferences. |
| 4. Image to action | Unimplemented | Business card extraction is outside this submission. |
| 5. Knowledge retrieval | Partial | Fixture documents with owner and version filtering, sourced replies, and external booking rules. General policy ingestion and conflict resolution are outside this implementation. |
| 6. Tool execution | Complete for simulated booking | Searches contacts and policy documents, checks availability, creates meetings and reminders, and drafts email. Drafts remain local. Pre-booking edits are supported. |
| 7. Failure recovery | Complete for the demo scenario | One-shot reminder failure, persisted partial completion, retry after restart, and duplicate prevention. |
| 8. User isolation | Complete for local demo | Separate generated sign-in codes, session-scoped state, and owner-scoped database queries. |

Availability checks the signed-in user’s calendar. Attendee calendars and active reminder delivery are simulated or outside scope. The supported phrasing is English and uses the fictional reference clock. A new booking cannot overwrite an outstanding failed reminder until it has been retried or explicitly dismissed.

See [Architecture](architecture.md), [Research report](research_report.md), and the [demo walkthrough](demo_walkthrough.md).
