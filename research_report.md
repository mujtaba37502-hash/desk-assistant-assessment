# Research and evaluation

## Problem

The assistant must turn a conversational scheduling request into observable actions. The user may leave details unspecified, change an existing proposal, ask a separate question, or request several related actions. The implementation needs to retain the facts that matter, verify who can act, and accurately describe which actions succeeded.

## Alternatives

| Design | Benefits | Costs |
|---|---|---|
| Model-directed agent calls scheduling tools until it considers the task complete | Flexible phrasing and dynamic tool order. A strong model can recover from unexpected conversation paths. | Requires model access and repeated calls. Useful tool errors still need application handling. The surrounding system must enforce every permission, calendar change and duplicate check. |
| Application-controlled workflow with validated language interpretation | The tool order, approval state and retry are explicit and easy to reproduce. A local parser keeps the core demo runnable offline. A model can extend phrasing through structured extraction. | Rules cover a limited vocabulary. The workflow must be extended for new actions. A model fallback may still misunderstand a request, so the proposed details remain visible for review. |

I selected the workflow for this assessment. The local interpreter has zero remote inference calls. The optional interpreter makes one call for a standalone phrase the local parser cannot resolve. It can only propose a new meeting. The model choice is configurable by account access and budget. Live quality, usage and pricing were not measured because this run had no API key.

I chose SQLite for local state. It stores an active proposal and account preferences independently of chat history. Keeping chat for display helps the demo, while the scheduling tools consume the current structured proposal. Foreign keys and uniqueness constraints protect the owner relationship and follow-up writes. Write transactions serialize competing approval attempts.

## Sources used

- Anthropic distinguishes predefined workflows from agent-directed tool loops. That distinction informed the decision to give the application control over the approval and retry stages. [Building effective agents](https://www.anthropic.com/research/building-effective-agents)
- Python’s SQLite reference explains connection and transaction behavior. I used separate connections per operation, explicit write transactions, and parameterized SQL queries. [sqlite3 documentation](https://docs.python.org/3/library/sqlite3.html)
- Python documents its HTTP server as a local development option with limited security checks. The app binds to loopback and uses fixture identities for the assessment. [http.server documentation](https://docs.python.org/3/library/http.server.html)
- OpenAI’s guides describe a Responses API request, strict output schemas, and app-managed tool execution. The optional model has a constrained output schema and no callable tools. The application does the database work after explicit approval. [Developer quickstart](https://developers.openai.com/api/docs/quickstart) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) · [Function calling](https://developers.openai.com/api/docs/guides/function-calling)

## Experiment

**Question.** Can title weighting and a small set of related terms improve top-result accuracy and abstention for the bundled policy collection?

- Exact overlap counts unique query terms present in the combined title and excerpt. The method returns no result when the count is zero.
- Weighted ranking gives direct title matches three points, excerpt matches one point, and related terms 0.75 points. It requires a minimum score and evidence beyond generic policy terms.
- Both methods received the same 16 labeled inputs and the same owner-scoped document set for each input. Each case expects one file or an abstention. Each timing is the median of 50 calls using the Python monotonic performance timer. Timings cover ranking, excluding database access and the browser.

| Method | Correct | Median ranking latency | Model calls |
|---|---:|---:|---:|
| Exact overlap | 9 / 16 | 0.041375 ms | 0 |
| Weighted title and synonyms | 12 / 16 | 0.040575 ms | 0 |

The weighted approach avoided several false matches on unrelated policy questions. It missed two relevant paraphrases about vendor appointments and the lobby. It also returned reception hours for questions about parcels and building ownership. Those false positives remain documented in [retrieval_benchmark.csv](retrieval_benchmark.csv). The small, hand-labeled fixture and repeated timing runs support a comparison on this corpus. They cannot establish general retrieval accuracy or a meaningful latency advantage at this scale.

## Acceptance evaluation and AI-tool use

The offline suite executed 27 cases and returned 27 passes after two retrieval-related cases were corrected and rerun. Two additional cases are marked **Not run** for image extraction and a live provider request. Evidence appears in [evaluation_results.csv](evaluation_results.csv), including state counts for the full workflow and recovery, stale and concurrent approvals, and an HTTP sign-in and logout check.

The Codex browser check exercised both demo accounts. Amina had one seeded meeting and no reminders or drafts before approval. After approval and failure recovery, her calendar had two meetings, one reminder and one draft. Bilal had one different meeting, no reminders or drafts, and no result for Amina’s external meeting policy.

Codex helped draft the parser, workflow, and tests. The initial AI-generated document loader assumed blank lines separated a title from its metadata. Running it on the supplied fixtures raised a parsing error. The final loader reads metadata from the actual labeled lines. Subsequent checks loaded all fixtures, retrieved the current policy, and verified that the superseded policy did not appear in the answer.
