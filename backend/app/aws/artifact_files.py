"""Each Artifact Version's file in S3, beside the Materials (ADR 0019)."""

from collections.abc import Callable, Sequence
from typing import Self
from urllib.parse import quote

from types_boto3_s3 import S3Client

from app.artifacts import ArtifactFileError, ArtifactId
from app.aws.clients import AwsError, delete_files, off_the_loop, s3_client
from app.core.config import Settings

_LINK_LIFETIME_S = 300


class S3ArtifactFiles:
    def __init__(self, s3: S3Client, *, bucket: str) -> None:
        self._s3 = s3
        self._bucket = bucket

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(s3_client(settings), bucket=settings.materials_bucket)

    async def store(self, artifact_id: ArtifactId, number: int, content: bytes) -> None:
        await _call(
            self._s3.put_object, Bucket=self._bucket, Key=_key(artifact_id, number), Body=content
        )

    async def url(self, artifact_id: ArtifactId, number: int, filename: str) -> str:
        disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
        return await _call(
            self._s3.generate_presigned_url,
            "get_object",
            Params={
                "Bucket": self._bucket,
                "Key": _key(artifact_id, number),
                "ResponseContentDisposition": disposition,
            },
            ExpiresIn=_LINK_LIFETIME_S,
        )

    async def erase(self, artifact_id: ArtifactId, numbers: Sequence[int]) -> None:
        """S3 deletes a missing key without complaint, so erasing twice is safe."""
        keys = [_key(artifact_id, number) for number in numbers]
        await _call(delete_files, self._s3, self._bucket, keys)


async def _call[**P, R](function: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
    try:
        return await off_the_loop(function, *args, **kwargs)
    except AwsError as error:
        raise ArtifactFileError(str(error)) from error


def _key(artifact_id: ArtifactId, number: int) -> str:
    return f"artifacts/{artifact_id}/{number}"
