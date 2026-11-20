"""The model interface, and its provider adapters (Anthropic first)."""

from cocall.llm.anthropic import AnthropicModel
from cocall.llm.model import Model, ModelError, TruncatedOutputError

__all__ = ["AnthropicModel", "Model", "ModelError", "TruncatedOutputError"]
