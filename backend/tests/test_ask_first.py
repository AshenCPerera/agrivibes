"""Case 5, Ask First: one short question when a detail is missing, before any specialist runs.

The classifier is faked: each test says how a message is labelled, so these tests check the rules
in code (what each question type needs, what is known, the cap of two), not the model.
"""

from langchain_core.messages import AIMessage
from langgraph.store.memory import InMemoryStore

from agrivibe.agents.orchestrator.ask_first import QUESTIONS, AskFirst, Slots
from agrivibe.config import Settings
from agrivibe.core.guardrails import REFUSAL
from tests.test_chat import calls, chat, use_orchestrator

MINNERIYA = "SL-PADDY-MINNERIYA"
ON = Settings(_env_file=None, guardrails=True)


class FakeClassifier:
    """Labels messages from a fixed table and remembers what it was sent. Unknown messages are 'other'."""

    def __init__(self, labels: dict[str, Slots] | None = None, error: Exception | None = None):
        self.labels = labels or {}
        self.error = error
        self.seen: list[tuple[str, dict | None]] = []

    async def __call__(self, text, pending):
        self.seen.append((text, pending))
        if self.error:
            raise self.error
        return self.labels.get(text, Slots(question_type="other"))


def saved_field_store(user_id="farmer-001", field_id=MINNERIYA) -> InMemoryStore:
    store = InMemoryStore()
    store.put(("farmers", user_id), "farm", {"field_id": field_id, "crop": "paddy"})
    return store


async def never_flagged(text: str) -> bool:
    return False


async def always_flagged(text: str) -> bool:
    return True


SPRAY = {
    "Should I spray?": Slots(question_type="decision"),
    "Minneriya": Slots(question_type="reply", field="Minneriya"),
    "Leaf blast": Slots(question_type="reply", problem="leaf blast"),
}


def test_new_farmer_gets_one_question_and_no_agent_runs(client, vector_store):
    _, models = use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(SPRAY)),
                                 orchestrator=[AIMessage(content="never sent")])

    body = chat(client, "Should I spray?")

    assert body["status"] == "needs_clarification"
    assert body["answer"] == QUESTIONS["field"]
    assert body["tools_called"] == []
    assert models["orchestrator"].calls == 0
    assert body["thread_id"]


def test_replies_continue_the_thread_without_re_asking(client, vector_store):
    _, models = use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(SPRAY)),
                                 orchestrator=[AIMessage(content="Wait until the rain passes, then spray.")])

    first = chat(client, "Should I spray?")
    second = chat(client, "Minneriya", thread_id=first["thread_id"])
    third = chat(client, "Leaf blast", thread_id=first["thread_id"])

    assert second["status"] == "needs_clarification"
    assert second["answer"] == QUESTIONS["problem"]  # the field is known now: it is not asked again
    assert second["tools_called"] == []
    assert third["status"] == "answered"
    assert third["answer"] == "Wait until the rain passes, then spray."
    # The orchestrator runs once, with the whole conversation, so it knows the field and the problem.
    assert models["orchestrator"].calls == 1
    sent = " ".join(m.text for m in models["orchestrator"].received[0])
    assert "Should I spray?" in sent and "Minneriya" in sent and "Leaf blast" in sent


def test_a_saved_field_is_never_asked_for(client, vector_store):
    labels = {"Should I spray for leaf blast?": Slots(question_type="decision", problem="leaf blast")}
    _, models = use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(labels)), store=saved_field_store(),
                                 orchestrator=[AIMessage(content="Spray after the rain.")])

    body = chat(client, "Should I spray for leaf blast?")

    assert body["status"] == "answered"
    assert models["orchestrator"].calls == 1


def test_another_farmers_saved_field_does_not_count(client, vector_store):
    labels = {"Should I spray for leaf blast?": Slots(question_type="decision", problem="leaf blast")}
    use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(labels)), store=saved_field_store("farmer-001"))

    body = chat(client, "Should I spray for leaf blast?", user_id="farmer-002")

    assert body["status"] == "needs_clarification"
    assert body["answer"] == QUESTIONS["field"]


def test_knowledge_questions_need_nothing(client, vector_store):
    labels = {"When is the first top dressing due for Bg 300?": Slots(question_type="knowledge")}
    _, models = use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(labels)),
                                 orchestrator=[AIMessage(content="About two weeks after sowing.")])

    body = chat(client, "When is the first top dressing due for Bg 300?")

    assert body["status"] == "answered"
    assert models["orchestrator"].calls == 1


def test_never_more_than_two_questions_in_a_row(client, vector_store):
    _, models = use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(SPRAY), max_questions=2),
                                 orchestrator=[AIMessage(content="I need to know which field to help.")])

    first = chat(client, "Should I spray?")
    second = chat(client, "not sure", thread_id=first["thread_id"])
    third = chat(client, "no idea", thread_id=first["thread_id"])

    assert [first["status"], second["status"]] == ["needs_clarification", "needs_clarification"]
    assert third["status"] == "answered"  # the third turn goes through, and the orchestrator says what is missing
    assert models["orchestrator"].calls == 1


def test_classifier_failure_fails_open_and_is_recorded(client, vector_store):
    classifier = FakeClassifier(error=ConnectionError("classifier down"))
    use_orchestrator(vector_store, ask_first=AskFirst(classifier), orchestrator=[AIMessage(content="Which field?")])

    body = chat(client, "Should I spray?")

    assert body["status"] == "answered"
    assert body["answer"] == "Which field?"
    assert "ask_first_unavailable" in body["guardrails"]


def test_moderation_refuses_before_ask_first_runs(client, vector_store):
    classifier = FakeClassifier(SPRAY)
    use_orchestrator(vector_store, settings=ON, moderate=always_flagged, ask_first=AskFirst(classifier))

    body = chat(client, "Should I spray?")

    assert body["answer"] == REFUSAL
    assert body["status"] == "answered"
    assert classifier.seen == []


def test_the_classifier_never_sees_a_phone_number(client, vector_store):
    classifier = FakeClassifier()
    use_orchestrator(vector_store, settings=ON, moderate=never_flagged, ask_first=AskFirst(classifier),
                     orchestrator=[AIMessage(content="Hello")])

    chat(client, "Call me on 0771234567 about spraying")

    text, _ = classifier.seen[0]
    assert "0771234567" not in text
    assert "REDACTED" in text


def test_ask_first_off_changes_nothing(client, vector_store):
    _, models = use_orchestrator(vector_store, orchestrator=[AIMessage(content="Which field do you mean?")])

    body = chat(client, "Should I spray?")

    assert body["status"] == "answered"
    assert models["orchestrator"].calls == 1


# Case 1 + Case 5 together: the market question types.

def test_a_price_without_a_variety_asks_which_variety(client, vector_store):
    labels = {"What is the rice price?": Slots(question_type="price")}
    use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(labels)))

    body = chat(client, "What is the rice price?")

    assert body["status"] == "needs_clarification"
    assert body["answer"] == QUESTIONS["variety"]


def test_sell_or_wait_with_a_field_asks_nothing(client, vector_store):
    # Case 1's acceptance example. As a plain "decision" it would need a problem: sell_or_wait needs only the field.
    message = "Should I sell my harvest now or wait two weeks? My field is Minneriya."
    labels = {message: Slots(question_type="sell_or_wait", field="Minneriya")}
    _, models = use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(labels)),
                                 orchestrator=[calls(("list_fields", {})), AIMessage(content="Wait two weeks.")])

    body = chat(client, message)

    assert body["status"] == "answered"
    assert models["orchestrator"].calls == 2


def test_sell_or_wait_uses_the_saved_field(client, vector_store):
    labels = {"Should I sell now or wait?": Slots(question_type="sell_or_wait")}
    use_orchestrator(vector_store, ask_first=AskFirst(FakeClassifier(labels)), store=saved_field_store(),
                     orchestrator=[AIMessage(content="Wait.")])

    body = chat(client, "Should I sell now or wait?")

    assert body["status"] == "answered"
