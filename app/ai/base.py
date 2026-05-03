from __future__ import annotations

from abc import ABC, abstractmethod

from app.models import AiResponse, Round1Result, SourceReviewResult


class BaseAIProvider(ABC):
    hosted = False

    @abstractmethod
    def generate(self, messages: list[dict], system_prompt: str, temperature: float, max_tokens: int) -> AiResponse:
        raise NotImplementedError

    @abstractmethod
    def summarize_findings(self, findings: list[dict], project_context: dict) -> Round1Result:
        raise NotImplementedError

    @abstractmethod
    def review_source_chunk(self, chunk: dict, prior_findings: list[dict], project_context: dict) -> SourceReviewResult:
        raise NotImplementedError

    @abstractmethod
    def blind_review_chunk(self, chunk: dict, perspective: str, project_context: dict) -> SourceReviewResult:
        raise NotImplementedError
