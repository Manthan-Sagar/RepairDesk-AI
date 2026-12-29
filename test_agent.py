import json
from pathlib import Path
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from agent import call, Details, answer
from storage import Store, Booking, SLOTS


@pytest.fixture(autouse=True)
def disable_tracing(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


@pytest.fixture
def store(monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return Store("sqlite://", "")


def run(store, key, text="", i=0):
    return call(store, store.rows()[i]["id"], key, text)


@pytest.mark.parametrize("key,text,status,fragment", [
    ("7", "", "invalid", "try"),
    ("", "", "unanswered", "follow-up"),
    ("1", "Actually, I will not be home", "clarify", "away"),
    ("3", "Come sometime after lunch, maybe", "clarify", "exact"),
    ("3", "Fan noisy, Lake Road, 11:00-13:00", "clarify", "full"),
    ("1", "Burning smell", "human", "Urgent"),
    ("1", "How much will the repair cost?", "human", "information"),
    ("1", "Do not call me again", "opt_out", "again"),
])
def test_assignment(store, key, text, status, fragment):
    doc = run(store, key, text)
    assert doc["status"] == status and fragment in doc["reason"]
    assert store.history()[0] == doc == store.logs.find_one()
    assert store.logs.count_documents({"human": True}) == int(status == "human")
    assert store.rows()[0]["slot"] == SLOTS[0]
    if status == "opt_out":
        with pytest.raises(ValueError):
            run(store, "1")
    if status == "invalid":
        assert run(store, "7")["human"]


def test_replace(store):
    assert run(store, "2")["replacement"] == "Leela"
    assert store.rows()[10]["slot"] == SLOTS[0]
    assert run(store, "3", "फ्रिज खराब है, मंदिर, 4 से 6", 1)["replacement"] == "Jay"
    assert store.rows()[1]["slot"] == SLOTS[3]


def test_follow_up(store):
    assert run(store, "1", "Fan noisy, Park, after lunch")["status"] == "clarify"
    assert run(store, "1", "9 to 11")["status"] == "confirmed"


def test_unique(store):
    with pytest.raises(IntegrityError), Session(store.engine) as db, db.begin():
        db.add(Booking(visit=store.rows()[11]["id"], day=store.day, tech=0, slot=SLOTS[0]))


def test_faq():
    assert "299" in answer("How much is the inspection fee?")
    assert "UPI" in answer("What payment methods do you accept?")
    assert "499" in answer("एसी सफाई का दाम?")


def test_training():
    rows = Path("training.jsonl").read_text(encoding="utf8").splitlines()
    assert len(rows) == 10
    for row in rows:
        Details.model_validate(json.loads(row)["output"])


@pytest.mark.parametrize("provider", ["OpenCode", "Gemini"])
def test_provider_chain(store, monkeypatch, provider):
    import agent
    from langchain_core.runnables import RunnableLambda

    def simulated_model(**kwargs):
        assert kwargs["api_key"] == "test-token"
        assert ("googleapis" in kwargs["base_url"]) == (provider == "Gemini")
        return RunnableLambda(lambda prompt: Details(
            intent="confirm", appliance="fan", problem="noise", landmark="Park",
            language="hinglish", preferred_slot=SLOTS[0]).model_dump_json())

    monkeypatch.setenv(provider.upper() + "_API_KEY", "test-token")
    monkeypatch.setattr(agent, "ChatOpenAI", simulated_model)
    agent.extractor.cache_clear()
    try:
        result = run(store, "1", "Fan noisy hai, Park ke paas, 9 se 11")
        assert result["status"] == "confirmed"
        assert result["detail"]["language"] == "hinglish"
    finally:
        agent.extractor.cache_clear()
