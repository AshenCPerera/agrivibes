"""Ask First (Case 5): one short clarifying question when an important detail is missing.

It runs once per turn, before the orchestrator's model is called, the same way InputModeration does
(core/guardrails.py): check, then either let the turn through or reply and `jump_to: end`, so no
specialist runs on a guess.

The split of work:
- A small classifier (an LLM with structured output) reads the farmer's message and says what kind of
  question it is and which details it names: field, problem, variety.
- Code, not the model, decides what each kind of question needs (NEEDS), what is still missing, and
  which fixed question to ask (QUESTIONS). So the rule is testable, and the question is always short.

What is known carries across turns in the thread state (`clarification`), so a reply never re-asks a
known detail, and never more than `max_questions` questions are asked in a row. A field saved in the
store for this farmer counts as known.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from agrivibe.agents.orchestrator.memory import Clarification
from agrivibe.core.guardrails import record, redact_phones

logger = logging.getLogger(__name__)

QuestionType = Literal["knowledge", "field_state", "decision", "sell_or_wait", "price", "reply", "other"]

# What each kind of question needs before any specialist runs (must-have 1).
NEEDS: dict[str, list[str]] = {
    "decision": ["field", "problem"],  # "Should I spray?": which field, and spray against what
    "field_state": ["field"],  # "Is my field stressed?"
    "sell_or_wait": ["field"],  # Market + Weather; the market tool covers both varieties
    "price": ["variety"],  # "What is the rice price?"
    "knowledge": [],  # guides, policies and records need nothing
    "other": [],
}

# One short, fixed question per missing detail, asked in this order.
QUESTIONS: dict[str, str] = {
    "field": "Which field is this about?",
    "problem": "What is the problem or task, for example a pest, a disease, yellow leaves or a fertiliser round?",
    "variety": "Which variety do you mean: Nadu or Samba?",
}


class Slots(BaseModel):
    """What the classifier reads from one farmer message."""

    question_type: QuestionType = Field(
        description=(
            "knowledge: about rates, varieties, schedules, subsidies or records in documents. "
            "field_state: how a field is doing now (stress, health, rain on it). "
            "decision: whether or when to do field work (spray, fertilise, apply, irrigate). "
            "sell_or_wait: whether to sell the harvest now or wait. "
            "price: a market price question. "
            "reply: an answer to the question AgriVibe just asked. "
            "other: greetings and anything else."
        )
    )
    field: str | None = Field(
        default=None,
        description="A field the farmer names (a place such as Minneriya, or an ID such as SL-PADDY-MINNERIYA). "
        "Null for 'my field' or when no field is named.",
    )
    problem: str | None = Field(
        default=None,
        description="What the work is about: a pest, disease or symptom (leaf blast, yellow leaves), or a named "
        "input or task (fungicide, urea, fertiliser, harvest). Null when only a bare verb such as 'spray' is given.",
    )
    variety: str | None = Field(
        default=None, description="Any rice or paddy variety the farmer names, such as Nadu, Samba or red raw rice."
    )


Classify = Callable[[str, Clarification | None], Awaitable[Slots]]

CLASSIFIER_PROMPT = """You label one message from a paddy farmer in Sri Lanka for AgriVibe, a farm assistant. \
Fill in only what the message itself says. Never guess a field, a problem or a variety.

Examples:
- "Should I spray?" -> decision, field null, problem null
- "Should I spray fungicide on SL-PADDY-POOR this week?" -> decision, field SL-PADDY-POOR, problem fungicide
- "I farm SL-PADDY-MINNERIYA. Should I apply fertiliser this week?" -> decision, field SL-PADDY-MINNERIYA, \
problem fertiliser
- "Is my field stressed?" -> field_state, field null
- "Should I sell my harvest now or wait two weeks? My field is Minneriya." -> sell_or_wait, field Minneriya
- "What was the price of Nadu rice last week?" -> price, variety Nadu
- "What is the price of red raw rice?" -> price, variety red raw rice (any named variety counts, even one \
AgriVibe has no prices for)
- "What is the rice price this week?" -> price, variety null
- "When is the first top dressing due for Bg 300?" -> knowledge"""


def llm_classifier(model: BaseChatModel) -> Classify:
    """Returns a classifier backed by the chat model's structured output."""
    structured = model.with_structured_output(Slots)

    async def classify(text: str, pending: Clarification | None) -> Slots:
        context = ""
        if pending:
            context = (
                f"AgriVibe just asked the farmer: \"{pending['question']}\" about a {pending['question_type']} "
                f"question. If the message answers it, use question_type reply.\n\n"
            )
        result = await structured.ainvoke([
            {"role": "system", "content": CLASSIFIER_PROMPT},
            {"role": "user", "content": f"{context}Message: {text}"},
        ])
        return result if isinstance(result, Slots) else Slots.model_validate(result)

    return classify


class AskFirst(AgentMiddleware):
    """Asks one short question when a detail the question needs is missing, before any specialist runs.

    Args:
        classify: Reads the type and details of a message. An LLM in the app; a fake in tests.
        max_questions: Questions asked in a row at most. After that the turn goes through anyway.
    """

    def __init__(self, classify: Classify, max_questions: int = 2):
        super().__init__()
        self.classify = classify
        self.max_questions = max_questions

    @hook_config(can_jump_to=["end"])
    async def abefore_agent(self, state: AgentState, runtime) -> dict[str, Any] | None:
        human = [m for m in state["messages"] if isinstance(m, HumanMessage)]
        if not human:
            return None
        pending: Clarification | None = state.get("clarification")
        try:
            # PII redaction runs before the *model* calls, which is after this hook: redact here too.
            slots = await self.classify(redact_phones(human[-1].text), pending)
        except Exception as error:  # noqa: BLE001 - fail open, like moderation: a helper should not end the chat
            logger.warning("ask-first classifier failed, message let through: %s", error)
            record("ask_first_unavailable", str(error))
            return {"clarification": None}

        named = {name: value for name in ("field", "problem", "variety") if (value := getattr(slots, name))}
        if pending and slots.question_type in ("reply", "other"):
            question_type, known = pending["question_type"], {**pending["known"], **named}
        else:
            question_type, known = slots.question_type, named
        if "field" not in known and (saved := self.saved_field(runtime)):
            known["field"] = saved  # must-have 4: never ask for a field the farmer already gave us

        missing = [need for need in NEEDS.get(question_type, []) if need not in known]
        asked = pending["asked"] if pending else 0
        if not missing or asked >= self.max_questions:
            return {"clarification": None}

        question = QUESTIONS[missing[0]]
        record("ask_first", f"{question_type}: missing {missing[0]}")
        clarification = Clarification(question_type=question_type, known=known, asked=asked + 1, question=question)
        return {"messages": [AIMessage(content=question)], "clarification": clarification, "jump_to": "end"}

    @staticmethod
    def saved_field(runtime) -> str | None:
        """The field saved for this farmer in the store, if any (the same key remember_the_farm reads)."""
        store = getattr(runtime, "store", None)
        context = getattr(runtime, "context", None)
        if store is None or context is None:
            return None
        saved = store.get(("farmers", context.user_id), "farm")
        return saved.value.get("field_id") if saved else None
