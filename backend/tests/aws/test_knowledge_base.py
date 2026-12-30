"""The AWS adapter against botocore's own stubs: the exact requests S3 and Bedrock receive."""

from collections.abc import Iterator
from uuid import uuid4

import boto3
import pytest
from botocore.stub import Stubber
from pydantic import SecretStr

from app.artifacts import ArtifactFileError
from app.aws import BedrockKnowledgeBase, S3ArtifactFiles
from app.core.config import Settings
from app.materials import DocumentState, DocumentStatus, KnowledgeBaseError
from app.materials.knowledge_base import Document

KB = {"knowledgeBaseId": "KBID000001", "dataSourceId": "DSID000001"}
MEETING, MATERIAL = uuid4(), uuid4()


class Stubs:
    def __init__(self) -> None:
        session = boto3.session.Session(
            aws_access_key_id="test", aws_secret_access_key="test", region_name="ap-south-1"
        )
        client = session.client  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        s3 = client("s3")
        self.files = S3ArtifactFiles(s3, bucket="materials")
        self.s3, self.agent, self.runtime = (
            Stubber(s3),
            Stubber(client("bedrock-agent")),
            Stubber(client("bedrock-agent-runtime")),
        )
        self.knowledge_base = BedrockKnowledgeBase(
            s3,
            self.agent.client,  # type: ignore[arg-type]
            self.runtime.client,  # type: ignore[arg-type]
            bucket="materials",
            knowledge_base_id="KBID000001",
            data_source_id="DSID000001",
        )


@pytest.fixture
def stubs() -> Iterator[Stubs]:
    stubs = Stubs()
    with stubs.s3, stubs.agent, stubs.runtime:
        yield stubs
        for stubber in (stubs.s3, stubs.agent, stubs.runtime):
            stubber.assert_no_pending_responses()


async def test_a_document_goes_to_s3_then_is_ingested_from_there_with_inline_metadata(
    stubs: Stubs,
) -> None:
    stubs.s3.add_response(
        "put_object",
        {},
        {
            "Bucket": "materials",
            "Key": f"documents/{MATERIAL}/1",
            "Body": b"%PDF",
            "ContentType": "application/pdf",
        },
    )
    stubs.agent.add_response(
        "ingest_knowledge_base_documents",
        {"documentDetails": []},
        KB
        | {
            "documents": [
                {
                    "content": {
                        "dataSourceType": "CUSTOM",
                        "custom": {
                            "customDocumentIdentifier": {"id": f"{MATERIAL}/1"},
                            "sourceType": "S3_LOCATION",
                            "s3Location": {"uri": f"s3://materials/documents/{MATERIAL}/1"},
                        },
                    },
                    "metadata": {
                        "type": "IN_LINE_ATTRIBUTE",
                        "inlineAttributes": [
                            {
                                "key": "meeting_id",
                                "value": {"type": "STRING", "stringValue": str(MEETING)},
                            },
                            {
                                "key": "shareable",
                                "value": {"type": "STRING", "stringValue": "false"},
                            },
                        ],
                    },
                }
            ]
        },
    )

    await stubs.knowledge_base.ingest(
        [
            Document(
                f"{MATERIAL}/1",
                {"meeting_id": str(MEETING), "shareable": False},
                b"%PDF",
                "application/pdf",
            )
        ]
    )


async def test_ingest_status_and_delete_requests_go_ten_documents_at_a_time(stubs: Stubs) -> None:
    ids = [f"{MATERIAL}/{n}" for n in range(1, 13)]
    for batch in (ids[:10], ids[10:]):
        stubs.agent.add_response(
            "delete_knowledge_base_documents",
            {"documentDetails": []},
            KB
            | {
                "documentIdentifiers": [
                    {"dataSourceType": "CUSTOM", "custom": {"id": id}} for id in batch
                ]
            },
        )

    await stubs.knowledge_base.withdraw(ids)


async def test_ingest_and_statuses_go_ten_documents_at_a_time_too(stubs: Stubs) -> None:
    ids = [f"{MATERIAL}/{n}" for n in range(1, 13)]
    for operation in ("ingest_knowledge_base_documents", "get_knowledge_base_documents"):
        for _ in range(2):
            stubs.agent.add_response(operation, {"documentDetails": []})

    await stubs.knowledge_base.ingest([Document(id, {"meeting_id": str(MEETING)}) for id in ids])
    await stubs.knowledge_base.statuses(ids)


async def test_files_are_erased_a_thousand_at_a_time_as_s3_allows(stubs: Stubs) -> None:
    keys = [f"documents/{MATERIAL}/{n}" for n in range(1_500)]
    stubs.s3.add_response("list_objects_v2", {"Contents": [{"Key": key} for key in keys]})
    for _ in range(2):
        stubs.s3.add_response("delete_objects", {})

    await stubs.knowledge_base.erase(MATERIAL)


async def test_statuses_map_to_indexing_indexed_or_failed_with_aws_reason(stubs: Stubs) -> None:
    def detail(id: str, status: str, reason: str | None = None) -> dict[str, object]:
        found: dict[str, object] = {
            **KB,
            "status": status,
            "identifier": {"dataSourceType": "CUSTOM", "custom": {"id": id}},
        }
        return found | ({"statusReason": reason} if reason else {})

    stubs.agent.add_response(
        "get_knowledge_base_documents",
        {
            "documentDetails": [
                detail("m/1", "INDEXED"),
                detail("m/2", "IN_PROGRESS"),
                detail("m/3", "IGNORED", "Unsupported file"),
                detail("m/4", "PARTIALLY_INDEXED"),
                detail("m/5", "TEXT_INDEXED"),
            ]
        },
        KB
        | {
            "documentIdentifiers": [
                {"dataSourceType": "CUSTOM", "custom": {"id": f"m/{n}"}} for n in range(1, 6)
            ]
        },
    )

    statuses = await stubs.knowledge_base.statuses(["m/1", "m/2", "m/3", "m/4", "m/5"])

    assert statuses == {
        "m/1": DocumentStatus(DocumentState.INDEXED),
        "m/2": DocumentStatus(DocumentState.INDEXING),
        "m/3": DocumentStatus(DocumentState.FAILED, "Unsupported file"),
        "m/4": DocumentStatus(DocumentState.FAILED, "PARTIALLY_INDEXED"),
        "m/5": DocumentStatus(DocumentState.INDEXED),
    }


async def test_a_meeting_audience_search_filters_on_meeting_materials_and_shareable(
    stubs: Stubs,
) -> None:
    stubs.runtime.add_response(
        "retrieve",
        {
            "retrievalResults": [
                {
                    "content": {"text": "Enterprise: 40 lakh"},
                    "location": {
                        "type": "CUSTOM",
                        "customDocumentLocation": {"id": f"{MATERIAL}/3"},
                    },
                },
                {"content": {"text": "no location"}},
            ]
        },
        {
            "knowledgeBaseId": "KBID000001",
            "retrievalQuery": {"text": "Enterprise price"},
            "retrievalConfiguration": {
                "managedSearchConfiguration": {
                    "numberOfResults": 20,
                    "filter": {
                        "andAll": [
                            {"equals": {"key": "meeting_id", "value": str(MEETING)}},
                            {"in": {"key": "material_id", "value": [str(MATERIAL)]}},
                            {"equals": {"key": "shareable", "value": "true"}},
                        ]
                    },
                }
            },
        },
    )

    chunks = await stubs.knowledge_base.retrieve(
        "Enterprise price",
        meeting_id=MEETING,
        material_ids=[MATERIAL],
        shareable_only=True,
        limit=20,
    )

    assert [(c.document_id, c.text) for c in chunks] == [(f"{MATERIAL}/3", "Enterprise: 40 lakh")]


async def test_a_document_refused_within_an_accepted_request_is_a_knowledge_base_error(
    stubs: Stubs,
) -> None:
    refused = {
        **KB,
        "status": "FAILED",
        "statusReason": "Metadata attribute 'x' has unsupported type",
        "identifier": {"dataSourceType": "CUSTOM", "custom": {"id": f"{MATERIAL}/1"}},
    }
    stubs.agent.add_response("ingest_knowledge_base_documents", {"documentDetails": [refused]})

    with pytest.raises(KnowledgeBaseError, match="unsupported type"):
        await stubs.knowledge_base.ingest([Document(f"{MATERIAL}/1", {"meeting_id": str(MEETING)})])


async def test_an_aws_error_is_a_knowledge_base_error(stubs: Stubs) -> None:
    stubs.s3.add_client_error("put_object", "AccessDenied")

    with pytest.raises(KnowledgeBaseError, match="AccessDenied"):
        await stubs.knowledge_base.store_original(MATERIAL, b"x")


async def test_the_original_opens_through_a_short_lived_link_named_as_uploaded() -> None:
    settings = Settings(
        aws_access_key_id="test",
        aws_secret_access_key=SecretStr("test"),
        materials_bucket="materials",
    )

    url = await BedrockKnowledgeBase.from_settings(settings).original_url(
        MATERIAL, "Q3 pricing.pdf"
    )

    assert url.startswith(f"https://materials.s3.ap-south-1.amazonaws.com/originals/{MATERIAL}?")
    assert "ap-south-1%2Fs3%2Faws4_request" in url
    assert "Q3%2520pricing.pdf" in url and "X-Amz-Expires=300" in url
    assert "response-content-type=application%2Fpdf" in url


async def test_a_partial_material_erasure_is_a_failure(stubs: Stubs) -> None:
    key = f"documents/{MATERIAL}/1"
    stubs.s3.add_response("list_objects_v2", {"Contents": [{"Key": key}]})
    stubs.s3.add_response("delete_objects", {"Errors": [{"Key": key, "Code": "AccessDenied"}]})

    with pytest.raises(KnowledgeBaseError):
        await stubs.knowledge_base.erase(MATERIAL)


async def test_a_partial_artifact_erasure_is_a_failure(stubs: Stubs) -> None:
    artifact = uuid4()
    stubs.s3.add_response(
        "delete_objects", {"Errors": [{"Key": f"artifacts/{artifact}/2", "Code": "AccessDenied"}]}
    )

    with pytest.raises(ArtifactFileError):
        await stubs.files.erase(artifact, [1, 2])


async def test_a_failed_part_upload_is_a_knowledge_base_error(stubs: Stubs) -> None:
    stubs.s3.add_client_error("put_object", "AccessDenied")

    with pytest.raises(KnowledgeBaseError, match="AccessDenied"):
        await stubs.knowledge_base.ingest(
            [Document(f"{MATERIAL}/1", {"meeting_id": str(MEETING)}, b"40 lakh")]
        )
