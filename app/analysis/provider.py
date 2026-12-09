"""Provider boundary for Stage 1. No network calls or model verification."""

from dataclasses import dataclass
from typing import Protocol

from pydantic import ValidationError

from .schemas import ProviderResponse
from .sources import PreparedSources

MAX_RESPONSE_BYTES = 1024 * 1024


class InvalidProviderResponse(ValueError):
    """The provider did not return a bounded, schema-validated response."""


class AnalysisProvider(Protocol):
    def extract(self, sources: PreparedSources) -> bytes:
        """Return UTF-8 JSON. Treat all fields of sources as untrusted data."""
        ...


@dataclass(frozen=True)
class FakeAnalysisProvider:
    """Return a scripted fixture verbatim, regardless of the tender text."""

    response: bytes

    def extract(self, sources: PreparedSources) -> bytes:
        return self.response


def extract_drafts(provider: AnalysisProvider, sources: PreparedSources) -> ProviderResponse:
    if not sources.locations:
        raise ValueError("No prepared source text is available for analysis")
    response = provider.extract(sources)
    if not isinstance(response, bytes) or len(response) > MAX_RESPONSE_BYTES:
        raise InvalidProviderResponse("Provider response must be JSON bytes within the size limit")
    try:
        return ProviderResponse.model_validate_json(response)
    except ValidationError:
        # Validation details can contain echoed source text.
        raise InvalidProviderResponse("Provider response does not match the analysis schema") from None
