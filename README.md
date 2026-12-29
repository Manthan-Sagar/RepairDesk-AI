# Shramii repair dispatch

A text simulation of tomorrow’s repair calls. Ten customers, three technicians and four waiting-list customers use fictional data. [Watch the three-minute captioned demo](demo.mp4) or read the [one-page integration design](integration.md).

## Run in Conda base

Use Python 3.13 in a Conda prompt. From the project directory run

```powershell
conda activate base
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
python -m streamlit run app.py
```

- Create a dedicated PostgreSQL database named `shramii` with `createdb -h localhost -U postgres shramii` once. Adjust `DATABASE_URL` for your credentials. Tables and mock visits are created on first run for tomorrow in local time.
- Set `MONGODB_URI` to the Atlas driver URI with URL-encoded credentials. Allow your current IP and grant read/write access to the `shramii` database. Never commit credentials.
- For an isolated demo, blank both database settings. This uses SQLite in `demo.db` and mongomock, with documents restored from the response log on startup. The video uses this mode. The first FAQ query downloads a multilingual MiniLM model through FastEmbed. Internet access is needed for that download.
- Set `GEMINI_API_KEY` for Gemini or `OPENCODE_API_KEY` for DeepSeek Flash. Choose the provider in the sidebar. Gemini is selected when configured. Offline mode accepts a comma-separated problem, landmark and time, e.g. `Fridge leaking, City Mall, 9 to 11`. Use the live model for unrestricted language. Restart Streamlit after editing `.env`.
- Set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` for tracing. Set `LANGSMITH_ENDPOINT` if your workspace is outside the default region. Run `python traces.py` to generate private links for a successful confirmation and an intentionally stale update after cancellation. It uses isolated mock stores and offline extraction. Share the runs with the reviewer through LangSmith.

## Try it

In Call simulator select a booked customer, press 1 or 3 and enter details. Try `फ्रिज खराब है, मंदिर, 4 से 6`. For a follow-up enter the missing time. Press 2 to cancel. Leave both fields empty for no answer. Overview simulates only pending calls. Schedule shows held and confirmed slots. Agent activity filters by human handoff. A cancellation or move assigns the vacancy to the first eligible waiting customer, assumed available for any slot.

```mermaid
flowchart TD
    A[Calling agent] -->|1 or 3| B[Detail agent]
    A -->|Cancel, invalid or unanswered| D[Decision agent]
    A -->|Second invalid key| H[Human handoff]
    B -->|Question| R[FAISS FAQ and prices]
    R -->|Known| D
    R -->|Unknown| H
    B -->|Urgent or unresolved| H
    B -->|Details or clarification| D
    H --> D
    D --> S[PostgreSQL schedule and response]
    S --> M[Atlas transcript and decision]
```

LangGraph routes a typed state per turn. The preceding response supplies context. LangChain formats the prompt and validates JSON through Pydantic. Failed extraction retries once before escalation. FAQ retrieval compares normalized multilingual vectors, checks topic and similarity, and quotes the stored answer. The mock inspection is ₹299 and AC cleaning ₹499. The final repair price is unknown.

## Database demonstration

PostgreSQL handles joins, ordering and atomic assignments. The schema is in `storage.py`. Customers have an ID, name and opt-out flag. Visits reference the mock customer ID and store date and status. Technicians have an ID and name. The waiting list stores visit ID and queue position. Schedule rows reference visits and technicians. Technician locks serialize allocations, and a unique constraint on day, tech and slot rejects conflicts. Each visit has at most one booking. Call responses retain the keypad input and a document for retrying failed Atlas writes.

```sql
SELECT t.name AS technician, s.slot, c.name AS customer, v.status
FROM schedule s
JOIN technicians t ON t.id = s.tech
JOIN visits v ON v.id = s.visit
JOIN customers c ON c.id = v.id
WHERE s.day = CURRENT_DATE + 1
ORDER BY t.name, s.slot;
```

MongoDB keeps variable-length transcripts, extracted fields and one-line decisions together. Replay uses the same document ID to avoid duplicates. In mongosh run

```javascript
use shramii
db.calls.findOne()
db.calls.find({human: true}, {visit: 1, reason: 1, detail: 1})
```

## Verification

Private LangSmith runs from the offline graph include a [successful confirmation](https://aws.smith.langchain.com/o/06041099-a3a6-4054-b078-d71313a0b13b/projects/p/58abce8d-7481-4e11-880e-bd7d9c4e1fba/r/b7063951-8f20-4e04-81a1-21b289e0889d) and a [rejected stale booking](https://aws.smith.langchain.com/o/06041099-a3a6-4054-b078-d71313a0b13b/projects/p/58abce8d-7481-4e11-880e-bd7d9c4e1fba/r/4afca0a6-660c-4c35-863d-028d65395a28).

Run `python -m pytest -q`. The tests isolate scheduling and extraction from live credentials. The first FAQ test requires the model download. [Training examples](training.jsonl) include ten English, Hindi and Hinglish records. No training is required.

| Assignment case | Observed offline result |
| --- | --- |
| 7 | Invalid key recorded. Second invalid key escalates. |
| No answer | Booking held for follow-up. |
| 1 then absent | Asked to cancel or change time. |
| After lunch, maybe | Asked for an exact slot. |
| Fully booked time | Offered available slots and kept existing booking. |
| Burning smell | Urgent human review. |
| Unknown repair cost | FAQ declined to quote a total and escalated. |
| Do not call again | Suppressed future calls and held current booking. |

The simulation makes no phone calls. An operator reviews flagged records through Agent activity. Production webhook handling and external ticket creation are design only.
