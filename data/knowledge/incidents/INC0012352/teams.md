# INC0012352 — Teams Chat

**Isabel:** The BOM import to ENOVIA just failed. It aborted validation and nothing was created.

**Isabel:** Pulling the job log now to find which row failed.

**Daniel:** The log points to row 87 — the material reference in that cell does not exist in the master data.

**Yuki:** I compared it to the BOM import mapping config. The template column maps to a material code, but the source data has a different value.

**Isabel:** Fixing the material reference in row 87 of the source workbook.

**Daniel:** Mapping looks correct once the value is fixed. Re-validating the corrected row.

**Isabel:** Re-running the import. It completed with the full BOM loaded.