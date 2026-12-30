"""The only AWS adapter: S3 and the Bedrock managed Knowledge Base (ADR 0010)."""

from app.aws.artifact_files import S3ArtifactFiles
from app.aws.knowledge_base import BedrockKnowledgeBase

__all__ = ["BedrockKnowledgeBase", "S3ArtifactFiles"]
