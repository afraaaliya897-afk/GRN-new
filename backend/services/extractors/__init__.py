from backend.config import Settings
from backend.services.extractors.base import ExtractionResult, ExtractorInterface
from backend.services.extractors.claude_extractor import ClaudeVisionExtractor
from backend.services.extractors.openai_extractor import OpenAIVisionExtractor

__all__ = ["ExtractionResult", "ExtractorInterface", "get_extractor"]


def get_extractor(model_choice: str, settings: Settings) -> ExtractorInterface:
    """Factory keeping the rest of the app decoupled from provider selection —
    swap/add a backend here without touching pipeline.py or the routers.
    """
    if model_choice == "gpt-4o":
        if not settings.openai_api_key:
            raise ValueError("OPENAI_API_KEY is not configured")
        return OpenAIVisionExtractor(api_key=settings.openai_api_key, model_name=settings.openai_vision_model)
    if model_choice == "claude":
        if not settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is not configured")
        return ClaudeVisionExtractor(api_key=settings.anthropic_api_key, model_name=settings.anthropic_vision_model)
    raise ValueError(f"Unknown model choice: {model_choice}")
