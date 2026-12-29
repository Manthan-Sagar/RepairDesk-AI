"""Create private LangSmith runs using isolated mock data."""
import os
import time
from uuid import uuid4

from langsmith import Client, tracing_context
from langsmith.utils import LangSmithNotFoundError
from langchain_core.tracers.langchain import wait_for_all_tracers
from agent import build
from storage import Store

if __name__ == "__main__":
    if not os.getenv("LANGSMITH_API_KEY"):
        raise SystemExit("Set LANGSMITH_API_KEY in .env first.")
    client = Client()
    store = Store("sqlite://", "")
    graph = build(store)
    uid = store.rows()[0]["id"]
    with tracing_context(enabled=True, client=client, project_name=os.getenv("LANGSMITH_PROJECT", "shramii-voice-agent")):
        for name, key, reply in [
            ("Confirmed visit", "1", "Fridge leaking, Mall, 9 to 11"),
            ("Stale booking after cancellation", "1", "Fan noisy, Park, 9 to 11")
        ]:
            run_id = uuid4()
            try:
                graph.invoke(dict(uid=uid, key=key, reply=reply, previous={}, offline=True),
                             config={"run_id": run_id, "run_name": name})
            except ValueError as exc:
                if "no longer callable" not in str(exc):
                    raise
            wait_for_all_tracers()
            client.flush()
            for attempt in range(10):
                try:
                    run = client.read_run(run_id)
                    print(name, run.status, run.url)
                    break
                except LangSmithNotFoundError:
                    if attempt == 9:
                        raise
                    time.sleep(2)
            if name == "Confirmed visit":
                with tracing_context(enabled=False):
                    graph.invoke(dict(uid=uid, key="2", reply="", previous={}, offline=True))
