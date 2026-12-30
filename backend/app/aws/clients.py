"""boto3 clients built from settings alone, each call bounded; and running a call off the loop."""

import functools
from collections.abc import Callable, Sequence
from itertools import batched

import anyio.to_thread
import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from types_boto3_bedrock_agent import AgentsforBedrockClient
from types_boto3_bedrock_agent_runtime import AgentsforBedrockRuntimeClient
from types_boto3_s3 import S3Client

from app.core.config import Settings

_TIMEOUT_S = 30.0
_MAX_ATTEMPTS = 3
# Bounded: a slow AWS call fails instead of holding a worker thread and its caller.
_BOUNDED = Config(
    connect_timeout=_TIMEOUT_S,
    read_timeout=_TIMEOUT_S,
    retries={"max_attempts": _MAX_ATTEMPTS, "mode": "standard"},
)


class AwsError(RuntimeError):
    """AWS refused or failed a request."""


def _session(settings: Settings) -> boto3.session.Session:
    """Credentials come from settings only, never boto3's own lookup of the environment."""
    return boto3.session.Session(
        aws_access_key_id=settings.aws_access_key_id or None,
        aws_secret_access_key=settings.aws_secret_access_key.get_secret_value() or None,
        region_name=settings.aws_region,
    )


def s3_client(settings: Settings) -> S3Client:
    # Regional, so links work on a new bucket at once, without S3's global redirect.
    # The stubs' overloads cover every AWS service, typed only for those installed.
    client = _session(settings).client  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    return client(
        "s3",
        endpoint_url=f"https://s3.{settings.aws_region}.amazonaws.com",
        config=_BOUNDED.merge(Config(s3={"addressing_style": "virtual"})),
    )


def bedrock_clients(
    settings: Settings,
) -> tuple[AgentsforBedrockClient, AgentsforBedrockRuntimeClient]:
    client = _session(settings).client  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    return (
        client("bedrock-agent", config=_BOUNDED),
        client("bedrock-agent-runtime", config=_BOUNDED),
    )


async def off_the_loop[**P, R](function: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
    """boto3 is synchronous: run the call in a worker thread. Raises AwsError."""
    return await on_threads_of(None, function, *args, **kwargs)


async def on_threads_of[**P, R](
    limiter: anyio.CapacityLimiter | None,
    function: Callable[P, R],
    *args: P.args,
    **kwargs: P.kwargs,
) -> R:
    """`off_the_loop`, on the worker threads `limiter` allows rather than those shared with
    everything else in the process."""
    try:
        return await anyio.to_thread.run_sync(
            functools.partial(function, *args, **kwargs), limiter=limiter
        )
    except (BotoCoreError, ClientError) as error:
        raise AwsError(f"AWS request failed: {error}") from error


def delete_files(s3: S3Client, bucket: str, keys: Sequence[str]) -> None:
    """S3 can accept a batch and still fail individual deletions. Keep the rows for retry."""
    for batch in batched(keys, 1000, strict=False):
        result = s3.delete_objects(
            Bucket=bucket,
            Delete={"Objects": [{"Key": key} for key in batch], "Quiet": True},
        )
        if errors := result.get("Errors"):
            raise AwsError(f"S3 failed to erase {len(errors)} files ({errors[0].get('Code')})")
