"""The only AWS adapter: Materials' files in S3 and their documents in the Bedrock managed
Knowledge Base's Custom data source (ADR 0010). boto3 is synchronous, so every call runs in a
worker thread."""

from collections.abc import Callable, Collection, Mapping, Sequence
from itertools import batched
from typing import Self, cast
from urllib.parse import quote

import anyio
from types_boto3_bedrock_agent import AgentsforBedrockClient
from types_boto3_bedrock_agent.type_defs import (
    DocumentIdentifierTypeDef,
    KnowledgeBaseDocumentDetailTypeDef,
    KnowledgeBaseDocumentTypeDef,
    MetadataAttributeTypeDef,
)
from types_boto3_bedrock_agent_runtime import AgentsforBedrockRuntimeClient
from types_boto3_bedrock_agent_runtime.type_defs import RetrievalFilterTypeDef
from types_boto3_s3 import S3Client

from app.aws.clients import (
    AwsError,
    bedrock_clients,
    delete_files,
    off_the_loop,
    on_threads_of,
    s3_client,
)
from app.core.config import Settings
from app.materials import (
    Chunk,
    Document,
    DocumentState,
    DocumentStatus,
    KnowledgeBaseError,
    MaterialId,
)
from app.transcript.model import MeetingId

_BATCH = 10
"""Documents per ingest, status or delete request: the API reference's limit."""
_PARALLEL_UPLOADS = 16
"""Parts stored in S3 at once, across every upload, on threads of their own: a live answer's
search never waits for one of theirs."""
_LINK_LIFETIME_S = 300
_INDEXED = {"INDEXED", "TEXT_INDEXED"}
"""TEXT_INDEXED: the managed Knowledge Base can search its text; newer than the SDK's list."""
_FAILED = {
    "FAILED",
    "IGNORED",
    "PARTIALLY_INDEXED",
    "METADATA_PARTIALLY_INDEXED",
    "METADATA_UPDATE_FAILED",
    "NOT_FOUND",
}


class BedrockKnowledgeBase:
    def __init__(
        self,
        s3: S3Client,
        agent: AgentsforBedrockClient,
        runtime: AgentsforBedrockRuntimeClient,
        *,
        bucket: str,
        knowledge_base_id: str,
        data_source_id: str,
    ) -> None:
        self._s3 = s3
        self._agent = agent
        self._runtime = runtime
        self._bucket = bucket
        self._upload_threads = anyio.CapacityLimiter(_PARALLEL_UPLOADS)
        self._ids = {"knowledgeBaseId": knowledge_base_id, "dataSourceId": data_source_id}

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        agent, runtime = bedrock_clients(settings)
        return cls(
            s3_client(settings),
            agent,
            runtime,
            bucket=settings.materials_bucket,
            knowledge_base_id=settings.knowledge_base_id,
            data_source_id=settings.knowledge_base_data_source_id,
        )

    async def store_original(self, material_id: MaterialId, content: bytes) -> None:
        await _call(
            self._s3.put_object, Bucket=self._bucket, Key=_original(material_id), Body=content
        )

    async def original(self, material_id: MaterialId) -> bytes:
        response = await _call(self._s3.get_object, Bucket=self._bucket, Key=_original(material_id))
        return await _call(response["Body"].read)

    async def original_url(self, material_id: MaterialId, filename: str) -> str:
        params = {
            "Bucket": self._bucket,
            "Key": _original(material_id),
            "ResponseContentDisposition": f"inline; filename*=UTF-8''{quote(filename)}",
        }
        if filename.lower().endswith(".pdf"):
            # Stored without a type; a browser opens a PDF at its page only when told it is one.
            params["ResponseContentType"] = "application/pdf"
        return await _call(
            self._s3.generate_presigned_url,
            "get_object",
            Params=params,
            ExpiresIn=_LINK_LIFETIME_S,
        )

    async def ingest(self, documents: Sequence[Document]) -> None:
        await self._upload_all([d for d in documents if d.content is not None])
        for batch in batched(documents, _BATCH, strict=False):
            response = await _call(
                self._agent.ingest_knowledge_base_documents,
                **self._ids,
                documents=[self._knowledge_base_document(d) for d in batch],
            )
            # A document can be refused within an accepted request; AWS then forgets it.
            for detail in response["documentDetails"]:
                status = _status(detail)
                if status.state is DocumentState.FAILED:
                    raise KnowledgeBaseError(f"AWS refused a document: {status.reason}")

    async def _upload_all(self, documents: Sequence[Document]) -> None:
        failure: BaseException | None = None
        try:
            async with anyio.create_task_group() as uploads:
                for document in documents:
                    uploads.start_soon(self._upload, document)
        except* KnowledgeBaseError as failures:
            # The port raises KnowledgeBaseError itself, not the task group's wrapper.
            failure = failures.exceptions[0]
        if failure is not None:
            raise failure

    async def _upload(self, document: Document) -> None:
        assert document.content is not None
        try:
            await on_threads_of(
                self._upload_threads,
                self._s3.put_object,
                Bucket=self._bucket,
                Key=_part(document.id),
                Body=document.content,
                ContentType=document.content_type,
            )
        except AwsError as error:
            raise KnowledgeBaseError(str(error)) from error

    def _knowledge_base_document(self, document: Document) -> KnowledgeBaseDocumentTypeDef:
        return {
            "content": {
                "dataSourceType": "CUSTOM",
                "custom": {
                    "customDocumentIdentifier": {"id": document.id},
                    "sourceType": "S3_LOCATION",
                    "s3Location": {"uri": f"s3://{self._bucket}/{_part(document.id)}"},
                },
            },
            "metadata": {
                "type": "IN_LINE_ATTRIBUTE",
                "inlineAttributes": [_attribute(k, v) for k, v in document.attributes.items()],
            },
        }

    async def statuses(self, document_ids: Sequence[str]) -> Mapping[str, DocumentStatus]:
        statuses: dict[str, DocumentStatus] = {}
        for batch in batched(document_ids, _BATCH, strict=False):
            response = await _call(
                self._agent.get_knowledge_base_documents,
                **self._ids,
                documentIdentifiers=[_identifier(id) for id in batch],
            )
            for detail in response["documentDetails"]:
                statuses[detail["identifier"].get("custom", {}).get("id", "")] = _status(detail)
        return statuses

    async def withdraw(self, document_ids: Sequence[str]) -> None:
        for batch in batched(document_ids, _BATCH, strict=False):
            await _call(
                self._agent.delete_knowledge_base_documents,
                **self._ids,
                documentIdentifiers=[_identifier(id) for id in batch],
            )

    async def erase(self, material_id: MaterialId) -> None:
        await _call(self._erase, material_id)

    def _erase(self, material_id: MaterialId) -> None:
        pages = self._s3.get_paginator("list_objects_v2").paginate(
            Bucket=self._bucket, Prefix=_part(f"{material_id}/")
        )
        stored = (o.get("Key") for page in pages for o in page.get("Contents", []))
        keys = [_original(material_id), *(key for key in stored if key)]
        delete_files(self._s3, self._bucket, keys)

    async def retrieve(
        self,
        query: str,
        *,
        meeting_id: MeetingId,
        material_ids: Collection[MaterialId],
        shareable_only: bool,
        limit: int,
    ) -> list[Chunk]:
        conditions = [
            _filter("equals", "meeting_id", str(meeting_id)),
            _filter("in", "material_id", [str(id) for id in material_ids]),
        ]
        if shareable_only:
            conditions.append(_filter("equals", "shareable", _text(True)))
        response = await _call(
            self._runtime.retrieve,
            knowledgeBaseId=self._ids["knowledgeBaseId"],
            retrievalQuery={"text": query},
            retrievalConfiguration={
                "managedSearchConfiguration": {
                    "numberOfResults": limit,
                    "filter": {"andAll": conditions},
                }
            },
        )
        return [
            Chunk(document_id, result["content"].get("text", ""))
            for result in response["retrievalResults"]
            if (
                document_id := result.get("location", {})
                .get("customDocumentLocation", {})
                .get("id")
            )
        ]


async def _call[**P, R](function: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
    try:
        return await off_the_loop(function, *args, **kwargs)
    except AwsError as error:
        raise KnowledgeBaseError(str(error)) from error


def _original(material_id: MaterialId) -> str:
    return f"originals/{material_id}"


def _part(document_id: str) -> str:
    return f"documents/{document_id}"


def _identifier(document_id: str) -> DocumentIdentifierTypeDef:
    return {"dataSourceType": "CUSTOM", "custom": {"id": document_id}}


def _attribute(key: str, value: str | bool) -> MetadataAttributeTypeDef:
    return {"key": key, "value": {"type": "STRING", "stringValue": _text(value)}}


def _text(value: str | bool) -> str:
    """The managed Knowledge Base refuses BOOLEAN attributes, so a flag is "true" or "false"."""
    return str(value).lower() if isinstance(value, bool) else value


def _filter(operator: str, key: str, value: object) -> RetrievalFilterTypeDef:
    # The stubs type a filter value as a mapping; the API takes any JSON value.
    return cast(RetrievalFilterTypeDef, {operator: {"key": key, "value": value}})


def _status(detail: KnowledgeBaseDocumentDetailTypeDef) -> DocumentStatus:
    status = detail["status"]
    if status in _INDEXED:
        return DocumentStatus(DocumentState.INDEXED)
    if status in _FAILED:
        return DocumentStatus(DocumentState.FAILED, detail.get("statusReason") or status)
    return DocumentStatus(DocumentState.INDEXING)
