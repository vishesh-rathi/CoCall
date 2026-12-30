"""The writer lays a drafter's draft out as the file of the Artifact's kind (ADR 0019)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactRequest,
    Block,
    BlockKind,
    DeckTheme,
    Draft,
    DraftingWriter,
    Length,
    Revision,
    Source,
    Version,
    VersionStatus,
)
from app.artifacts.themes import DeckTemplate, preset_template

AT = datetime(2026, 12, 14, 10, 30, tzinfo=UTC)


class Drafted:
    async def draft(
        self, artifact: Artifact, revision: Revision | None = None, *, meeting: str = ""
    ) -> Draft:
        return Draft("Follow-up", (Block(kind=BlockKind.PARAGRAPH, text="Hi."),), ())


async def meeting_name(meeting_id: UUID) -> str:
    return "Acme\x01Logistics"


async def templates(theme: DeckTheme | None) -> DeckTemplate:
    return preset_template("boardroom")


async def test_a_control_character_in_the_meetings_name_is_no_obstacle() -> None:
    writer = DraftingWriter(
        meeting_name, templates, document=Drafted(), spreadsheet=Drafted(), deck=Drafted()
    )
    request = ArtifactRequest(
        ArtifactKind.DOCUMENT, "A recap", Length.SHORT, frozenset({Source.TRANSCRIPT})
    )
    versions = (Version(1, VersionStatus.WRITING, AT),)

    written = await writer.write(Artifact(uuid4(), uuid4(), "Asha", request, AT, versions))

    assert written.filename == "acme-logistics-follow-up-14-Dec-2026.docx"
