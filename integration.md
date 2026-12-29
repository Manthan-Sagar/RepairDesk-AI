# Booking platform integration

```mermaid
flowchart LR
  A[Booking API] -->|Tomorrow's visits| B[Dispatch worker]
  B -->|Start call| C[Telephony provider]
  C -->|Signed events| D[Webhook inbox]
  D --> E[LangGraph]
  E --> F[(PostgreSQL)]
  F -->|Outbox| G[(MongoDB Atlas)]
  F -->|Booking updates| A
  E -->|Review ticket| H[Dispatcher]
```

### Booking and calling

At 17:00 India time, fetch tomorrow’s visits, technician availability and the ordered waiting list with `GET /dispatch?date=YYYY-MM-DD`. Upsert by platform ID. Check consent and opt-out before each `POST /calls`. Send visit ID, language and keypad prompt. Use visit ID plus attempt number as the idempotency key.

### Incoming events

Verify provider signatures and timestamps on `POST /webhooks/calls`. Save event ID, call ID, visit ID, sequence number, key, transcript or final call status in a durable inbox before returning 202. Ignore duplicate event IDs. Reject invalid signatures and route out-of-order events for reconciliation. Resume the graph by call ID.

### Storage and updates

PostgreSQL holds customers, visits, technicians, waiting_list, call_responses and schedule. Lock affected slots and commit the schedule and outgoing events together. A unique day, technician and slot prevents double booking. Upsert transcripts, extracted details and decisions into MongoDB by event ID.

Send `PATCH /visits/{id}` with status, technician, slot, reason and expected version. On conflict, refresh availability and offer alternatives. Send urgent or unresolved cases to `POST /review-tickets` with visit ID, priority and transcript reference. A dispatcher records the resolution through the booking platform.

### Recovery

Retry timeouts and 5xx responses with backoff and the same idempotency key. After three attempts alert the dispatcher. Keep booking holds on no answer, parsing failure or unclear intent. Store opt-outs before queuing further contact. Reconcile unacknowledged updates before technicians depart.
