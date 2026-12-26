import asyncio
from typing import BinaryIO

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from adelia.config import settings

#: Where every writer of a blob puts it (routers/documents.upload_document,
#: services/telegram_diary). A key anywhere else names a row that never had a
#: file: the batch row of an Apple Health or CCD import, a demo document.
BLOB_KEY_PREFIX = "users/"
#: `documents.metadata` flags of a row whose file does not exist or is leaving.
#: Here, next to the storage client, and not in the router that reads them:
#: scripts/blob_archive.py runs every night inside the backup and must not
#: import the whole API (OCR, speech and chat clients) to learn two strings.
NO_FILE_FLAGS = ("demo_seed", "audio_deleted_scheduled")


class S3Storage:
    def __init__(self, bucket: str | None = None) -> None:
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(signature_version="s3v4"),
        )
        # Another bucket than the app's only for scripts/blob_archive.py, which
        # restores a backup into a scratch bucket to prove it restores.
        self._bucket = bucket or settings.s3_bucket

    async def put_object(self, key: str, body: BinaryIO, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=body,
            ContentType=content_type,
        )

    async def get_object(self, key: str) -> StreamingBody:
        response = await asyncio.to_thread(
            self._client.get_object, Bucket=self._bucket, Key=key
        )
        return response["Body"]

    async def delete_object(self, key: str) -> None:
        await asyncio.to_thread(
            self._client.delete_object, Bucket=self._bucket, Key=key
        )

    async def generate_presigned_url(self, key: str, expires_in: int = 3600) -> str:
        return await asyncio.to_thread(
            self._client.generate_presigned_url,
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    async def ensure_bucket(self) -> None:
        """Create the bucket if it does not exist (a restore into a fresh one)."""
        try:
            await asyncio.to_thread(self._client.head_bucket, Bucket=self._bucket)
        except ClientError:
            await asyncio.to_thread(self._client.create_bucket, Bucket=self._bucket)
