# INC0012352 — Engineer Notes

## Notes

- The import aborts during validation, so no partial BOM data is written to ENOVIA — safe to re-run after correction.
- The failing row is always flagged with its row number in the job log; always check that first.
- A missing material reference in the source is nearly always a mapping mismatch in the template, not a system fault.

## Known Fixes
1. Validate a single offending row after editing the source data:
   `enovia item validate --row 87`
   — Confirms the corrected material reference resolves before the full import.

2. Fix the material reference directly in the source workbook:
   `enovia bom-import patch --row 87 --field material_reference`
   — Corrects the bad value in the source data without re-editing the file.

3. Re-run the import after data correction:
   `enovia bom-import run --input bom_import.xlsx`
   — Reprocesses the corrected BOM into ENOVIA.