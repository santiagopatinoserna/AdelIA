"""A deletion date for the consultation recordings that never got one.

Revision ID: 0031_old_consultation_audio
Revises: 0030_birth_and_growth

The DPIA and /privacidad promise that the audio of a visit is a means to its
transcript and goes: 48 hours after it is transcribed, 7 days after the upload
if it could not be. The date is a row of `blob_tombstones`, written at upload
since the 2026-08-31 audit (item 1.9). A recording uploaded before that whose
pipeline died has no row, so nothing removes it, and since the review of
2026-12-14 it only gets one if somebody reprocesses the visit. Santiago
decided on 2026-12-15 that the old ones comply from the next deploy, without
anybody writing to production by hand.

It is the rule in force (routers/documents.AUDIO_GRACE_PROCESSED and
AUDIO_GRACE_UNPROCESSED), counted from the moment this runs and not from the
upload: counted from the upload every one of them would be overdue, and a
visit that was never transcribed would lose its audio within the hour, with no
time left to retry it. The figures are written out here because a migration
must not change when the code does; the test holds the two together.

Which rows: `source = 'consulta'`, an audio type, a key where a file can be
(`users/`), no row in `blob_tombstones` and no `audio_deleted_scheduled` in the
metadata. The last one is how a recording that was dated and already swept
looks, because the sweep drops the tombstone with the file. Documents she
erased are included: their audio is owed a date as much as any other. An audio
she filed as a document (`source = 'web'`) is hers to keep and is not touched.

Running it twice changes nothing: every row it dates gets the same mark the
pipeline leaves, so a second run finds none, also after the sweep.

What it cannot know is whether the file is still there. An old recording whose
audio was lost some other way gets a date too: its page may say for up to 7
days that the audio waits for a retry, and the sweep then finds nothing to
delete, which it already tolerates.

Going back does NOT undo it. The dates stay, because taking them away would
put the recordings back outside the policy, and no later code depends on their
absence. Whatever the hourly sweep deleted meanwhile cannot be returned by any
downgrade: the audio is gone, and the daily copy never had it (the backup
leaves consultation audio out on purpose). The transcripts are not touched in
either direction.
"""
import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0031_old_consultation_audio"
down_revision: Union[str, None] = "0030_birth_and_growth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.0031_old_consultation_audio")

_DATE_THEM = r"""
WITH undated AS (
    SELECT d.id, d.s3_key, coalesce(d.raw_text ~ '\S', false) AS transcribed
    FROM documents d
    WHERE d.source = 'consulta'
      AND d.mime_type LIKE 'audio/%'
      AND d.s3_key LIKE 'users/%'
      AND coalesce(d.metadata ->> 'audio_deleted_scheduled', 'false') <> 'true'
      AND NOT EXISTS (SELECT 1 FROM blob_tombstones b WHERE b.s3_key = d.s3_key)
    FOR UPDATE OF d
), dated AS (
    INSERT INTO blob_tombstones (s3_key, not_before)
    SELECT s3_key, now() + CASE WHEN transcribed THEN interval '48 hours'
                                ELSE interval '7 days' END
    FROM undated
    ON CONFLICT (s3_key) DO NOTHING
)
UPDATE documents
SET metadata = CASE WHEN jsonb_typeof(metadata) = 'object' THEN metadata
                    ELSE '{}'::jsonb END || '{"audio_deleted_scheduled": true}'::jsonb
FROM undated
WHERE documents.id = undated.id
"""


def upgrade() -> None:
    dated = op.get_bind().execute(sa.text(_DATE_THEM)).rowcount
    logger.info(
        "%s consultation recordings without a deletion date now have one: "
        "48 hours if transcribed, 7 days if not", dated)


def downgrade() -> None:
    logger.warning(
        "the deletion dates this revision wrote stay, and the consultation audio the "
        "sweep deleted since then cannot be returned: no copy of it exists")
