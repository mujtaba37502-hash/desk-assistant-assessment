# Recorded demo walkthrough

Use a freshly seeded database. Open the browser at the local app address and sign in as Amina. Record the browser window. Keep the terminal and demo codes outside the capture.

| Time | Show | Explain |
|---|---|---|
| 0:00–0:45 | Conversation panel, fixture time, and seeded calendar | The app uses synthetic data and runs locally. |
| 0:45–2:10 | Ask for a meeting with Ahmed tomorrow at 2 PM, a draft, and a reminder one hour before. Choose Ahmed Raza and move to 2:30 PM when the app finds the conflict. | Contact resolution and calendar checks run before approval. Open the calendar to show that the new meeting has not been written yet. |
| 2:10–3:40 | Change to 3 PM. Arm **Fail next reminder**, then choose **Approve booking**. Inspect the saved meeting and draft, then choose **Retry reminder**. | Only the current proposal can be approved. The first two actions survived and retry writes the missing reminder once. |
| 3:40–4:45 | Type “Never schedule my internal meetings before 11 AM and keep them to 45 minutes by default.” Ask for a meeting with the development team tomorrow at 10 AM, then correct it to 11 AM. | Preferences are stored independently of the conversation and applied to a new proposal. |
| 4:45–5:30 | Ask “What is our external meeting policy?” and show the version 2 source. | The app filters out superseded documents and gives a source for its answer. |
| 5:30–6:20 | Sign out, sign in as Bilal, and show a different calendar, contacts, and empty conversation. Ask about the external meeting policy again. | The signed-in session determines which records and documents can be used. |
| 6:20–7:30 | Show the architecture, evaluation results and retrieval comparison. | Explain the approval token, retry key, design trade-offs, and current limits. |

For the live review, practice changing a preference, tracing a message from the browser to SQLite, and explaining how the retry finds the same meeting.
