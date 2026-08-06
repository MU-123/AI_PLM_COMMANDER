# Runbook: CAD File Upload Failed

## Symptom
Upload of large CAD files (CAPart/CATProduct > 1 GB) to 3DSpace fails near the
end of transfer with "File upload failed: storage quota exceeded" or
"cannot allocate temp space".

## Affected Components
- Upload worker service (upload-worker)
- 3DSpace file store / temp storage
- Client upload cache

## Steps to Resolve
1. Check disk space on the file store and temp partition.
   `df -h` and inspect the upload scratch directory.
2. Free space or raise the storage quota for the affected vault.
3. Restart the upload worker service.
   `systemctl restart upload-worker`
4. Clear the upload cache and retry the transfer.
5. If large files fail repeatedly, raise the chunking limit or enable resumable
   uploads.

## Preventions
- Monitor storage usage with alerts at 80% capacity.
- Enable chunked resumable upload for large models.