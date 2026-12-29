"""Create private LangSmith runs using isolated mock data."""
import os
from uuid import uuid4

from langsmith import Client, tracing_context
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
    with tracing_context(enabled=True, project_name=os.getenv("LANGSMITH_PROJECT")):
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
            print(name, client.read_run(run_id).url)
            if name == "Confirmed visit":
                with tracing_context(enabled=False):
                    graph.invoke(dict(uid=uid, key="2", reply="", previous={}, offline=True))
