"""Demo model for mock mode: valid replies for every pipeline task.

Why not the plain `MockProvider`: its default reply is a placeholder string,
which every validated stage correctly rejects, so a mock-mode run would end
full of errors. This provider answers each task with a reply that passes
validation, chosen by the kind of request (the instruction wording).

It makes no real judgement. Scores, findings and relations are fixed. The one
thing it does honestly is claims: it quotes the first sentence of the text it
was given, so the evidence check (rule 4) really verifies the excerpt. Relations
are always a cautious RELATED, never a contradiction (rule 5).
"""

import json
import re

from app.llm.provider import (
    LLMRequest,
    LLMResponse,
    MockProvider,
    build_prompt,
    estimate_tokens,
)


def _text_of(request: LLMRequest) -> str:
    """The paper text from the claims prompt block ('Title: ...\\nText: ...')."""
    _, _, body = request.untrusted_text.partition("\nText: ")
    return body.strip()


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0].strip()


class DemoProvider(MockProvider):
    name = "mock"
    model = "demo-1"

    # Builds its own response instead of calling the parent's provider method:
    # the guard test (rule 1) forbids any provider call outside provider.py, and
    # this class has nothing to call through to anyway.
    def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        text = self._reply(request)
        return LLMResponse(
            text=text,
            input_tokens=estimate_tokens(build_prompt(request)),
            output_tokens=estimate_tokens(text),
            provider=self.name,
            model=self.model,
        )

    def _reply(self, request: LLMRequest) -> str:
        ins = request.instructions
        if "You judge whether one research paper is relevant" in ins:
            return json.dumps({"score": 0.8, "reason": "Offline demo: fixed score."})
        if "You analyse one research paper" in ins:
            return json.dumps({
                "problem": "Offline demo analysis (fixed text, not a real reading).",
                "methodology": "Not analysed in demo mode.",
                "key_findings": ["Demo mode does not read the paper."],
                "datasets": [],
            })
        if "You extract the main claims" in ins:
            sentence = _first_sentence(_text_of(request))
            return json.dumps({"claims": [
                {"text": sentence, "type": "RESULT", "excerpts": [sentence]}
            ]})
        if "You compare two claims" in ins:
            return json.dumps({"relation": "RELATED", "confidence": 0.5, "comparable": False,
                               "explanation": "Offline demo: same topic, not judged."})
        return "[offline demo response]"
