# T4 · Score validation and compilation (standard worker)

**Goal.** Semantic validation of a score document with actionable errors, and compilation to the bank `Music` document.

**Files you own.** `tide/music/validate.py`, `tide/music/compile.py`.

**Acceptance tests (must pass unchanged).** `tests/music/test_validate.py`, `tests/music/test_compile.py`.

**Depends on.** T1 (`clock`, `harmony`, `notes` - merged before you start) and T2 (`instruments.validate_instrument`, `ARTICULATIONS`; merged before you start). Do not duplicate their logic. Schema validity is checked by the caller (`tide.schemas.documents.schema_errors`); you check what the schema cannot.
