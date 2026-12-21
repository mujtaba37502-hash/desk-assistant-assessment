# Architecture and data flow

```mermaid
flowchart LR
    Browser["Browser chat and approval controls"]
    HTTP["Loopback HTTP server"]
    Session["Demo code and session lookup"]
    Workflow["Assistant workflow"]
    Parser["Local language parser"]
    Model["Optional structured model fallback"]
    Tools["Owner-scoped tools"]
    DB[("SQLite")]
    Fixtures["Synthetic fixture loader"]

    Browser -->|"Message or approval token"| HTTP
    HTTP --> Session
    Session -->|"Server-resolved owner"| Workflow
    Workflow --> Parser
    Parser -.->|"Unmatched standalone input"| Model
    Model -.->|"Validated meeting fields"| Workflow
    Workflow -->|"Read or approved mutation"| Tools
    Tools --> DB
    Fixtures --> DB
    Workflow -->|"Proposal or actual tool outcome"| HTTP
    HTTP --> Browser
```

1. `server.py` accepts same-origin JSON from the browser. Sign-in exchanges a generated per-user code for an expiring opaque session cookie. The server resolves the owner on every request.
2. `language.py` extracts date, time and duration expressions. `assistant.py` merges them with the pending workflow. Contacts are resolved against the signed-in user’s saved contacts. Missing details and ambiguous names prompt a question.
3. The workflow checks applicable preferences and policy, reminder feasibility, and availability. A complete proposal gets a fresh token. A valid correction replaces that token. An unrelated supported question leaves the proposal open.
4. An explicit approval action presents that token. Inside a SQLite write transaction, the workflow checks the current proposal and rechecks calendar availability, then saves the meeting and requested follow-ups. The simulated reminder failure keeps the saved meeting and draft and persists the outstanding reminder action.
5. Retry uses the original meeting ID. Unique keys prevent duplicate reminders and drafts. Repeated approval of a completed operation reports the existing state.
6. `retrieval.py` ranks only documents already filtered by the signed-in owner, effective date, and status. The bundled training document exposes a curated factual excerpt. Retrieved text has no route to tool execution. The external meeting constraints are explicitly configured in application code for the supplied fixture.

The demo runs a single local server. Session cookies expire after eight hours or when the server restarts. Two separate browser sessions can share the same local database while their user data stays isolated.
