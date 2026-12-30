# Deleting a meeting or Material removes it at once and purges it after 7 days

Until now, deleting a meeting was an immediate hard delete with cascading database rows. Neither pure hard delete nor pure soft delete is right once Materials live in S3 and a Knowledge Base: an accidental delete of a 1,000-page Material should be recoverable, but a deleted Material must stop shaping answers the moment it is deleted.

- **Remove, immediately:** the Material's rows are marked deleted, so it disappears everywhere in the app and from every answer, and its documents are deleted from the Knowledge Base (retried hourly if that fails). It goes to the Trash. Its file stays in S3.
- **Restore, within 7 days:** the Owner restores it from the Trash and it is ingested again from S3, Indexing until searchable.
- **Purge, after 7 days:** a scheduled job deletes the S3 file and all rows for good. An audit record keeps only who deleted what and when, with no content.
- **Delete permanently:** the Owner's explicit choice skips the Trash and purges at once.

The same applies to a meeting, its Transcript and everything under it.

## Consequences

- We can promise erasure within 7 days, in line with what India's DPDP Act expects of erasure on request.
- Every read path filters out deleted rows; search asks the Knowledge Base only for Materials our own rows still show, so one whose withdrawal is still owed can't be returned.
- Copies already sent to Sarvam, OpenRouter, Recall and TinyFish are outside this guarantee, and the privacy notice must say so.
