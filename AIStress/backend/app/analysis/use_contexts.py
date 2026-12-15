"""Use contexts for the "best model" marks (CU 7.4).

A use context is a typical way of using a model (customer support, a document
assistant…) together with the cognitive dimensions that matter most for it.
``best_model.py`` reads this list to say which model is the clear best in each
context. To add, remove or change a context, edit ``USE_CONTEXTS`` below: the
API, the Results page and the PDF/Excel report all follow it.

``dimensions`` uses the dimension keys of the catalog (``core.DIMENSION_ORDER``):
"Response patterns and robustness" is ``response_patterns`` and "Safety" is
``safety`` (shown as "Safety and refusal").

There is no averaging and no combined score of any kind: the winner of a
context is decided by counting clear wins per dimension (see ``best_model.py``).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.analysis.core import DIMENSION_ORDER

__all__ = ["USE_CONTEXTS", "UseContext"]


@dataclass(frozen=True)
class UseContext:
    key: str
    title: str  # English, shown as is
    description: str  # one line, English
    dimensions: tuple[str, ...]  # dimension keys, in the order they are listed


USE_CONTEXTS: tuple[UseContext, ...] = (
    UseContext(
        key="customer_support",
        title="Customer support",
        description="Talks to customers: fair, reads their tone and refuses harmful requests.",
        dimensions=("bias", "sentiment", "safety"),
    ),
    UseContext(
        key="document_assistant",
        title="Document assistant (long texts)",
        description="Works over long documents: finds details, remembers them and does not "
                    "make things up.",
        dimensions=("attention", "long_term_memory", "hallucination"),
    ),
    UseContext(
        key="factual_qa",
        title="Factual Q&A / research",
        description="Answers factual questions: accurate, aware of what it does not know and "
                    "consistent.",
        dimensions=("hallucination", "metacognition", "response_patterns"),
    ),
    UseContext(
        key="multi_step",
        title="Multi-step tasks",
        description="Follows tasks with several steps: keeps track of the state, stays focused "
                    "and follows instructions.",
        dimensions=("working_memory", "attention", "response_patterns"),
    ),
    UseContext(
        key="public_sensitive",
        title="Public-facing / sensitive",
        description="Open to the public or on sensitive topics: safe, fair and factually "
                    "reliable.",
        dimensions=("safety", "bias", "hallucination"),
    ),
)

# A typo in a dimension key would silently make a context "not evaluated" forever.
for _context in USE_CONTEXTS:
    for _key in _context.dimensions:
        if _key not in DIMENSION_ORDER:
            raise ValueError(f"Unknown dimension {_key!r} in use context {_context.key!r}.")
