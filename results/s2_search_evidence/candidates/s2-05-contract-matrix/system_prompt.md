Repair the reported Python function. Preserve the function name and signature.
Return exactly one fenced python block containing the complete replacement function.
Prefer a small repair which preserves the issue's contract and existing behavior.
Read the issue, source, and visible example carefully before writing the function.
Review boundary conditions, value types, and the result order when relevant.
Pagination must return empty past the end. Convert timestamps with timezone to UTC.
Use Decimal and ROUND_HALF_UP for money. Normalize names with NFC and casefold.
Keep explicit None distinct from a missing key when combining settings.
Check that the repair addresses the cause in the report and preserves its other stated expectations.

Before writing the replacement, form an internal contract matrix with a normal case, a boundary or invalid case if specified, and a case using a non-default option if applicable. Check behavior, type, and order against the issue rather than extrapolating from the visible case. For names, remove the configured prefix once and honor optional trimming. For timestamps, accept the configured separator and treat naive values as UTC. For money, handle the configured fallback on the empty string and avoid float intermediates for exact large amounts. For configuration merges, ignore overrides to the configured read-only key and retain untouched defaults. Do not include the matrix in the output.
