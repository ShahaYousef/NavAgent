"""NavAgent custom exceptions."""
from __future__ import annotations


class NavAgentError(Exception):
    """Base exception for NavAgent."""


class MissingConfig(NavAgentError):
    """Required configuration/API key is missing."""


class PolicyViolation(NavAgentError):
    """A guardrail was violated (hallucination, budget, etc.)."""


class ToolBadResponse(NavAgentError):
    """An external tool/API returned an unexpected response."""


class HallucinationDetected(NavAgentError):
    """LLM generated an unverified factual claim."""


class BudgetExceeded(NavAgentError):
    """Generated plan exceeds user budget."""


class VerificationFailed(NavAgentError):
    """A place could not be verified via any tool."""


class ScraperError(NavAgentError):
    """Web scraper encountered an error."""
