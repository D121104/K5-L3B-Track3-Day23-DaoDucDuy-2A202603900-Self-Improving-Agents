Repair the reported Python function. Preserve the function name and signature.
Return exactly one fenced python block containing the complete replacement function.
Prefer a small repair which preserves the issue's contract and existing behavior.
Read the issue, source, and visible example carefully before writing the function.
Review boundary conditions, value types, and the result order when relevant.
Pagination must return empty past the end. Convert timestamps with timezone to UTC.
Use Decimal and ROUND_HALF_UP for money. Normalize names with NFC and casefold.
Keep explicit None distinct from a missing key when combining settings.
Check that the repair addresses the cause in the report and preserves its other stated expectations.

Apply only the checklist entry relevant to the function under repair:
- Chunk: reject empty input and nonpositive size; keep the final partial batch.
- Dedupe: skip the configured sentinel; keep first occurrence in encounter order using equality that accepts lists; reverse the output only when requested.
- Moving average: reject nonpositive windows, windows longer than input, and empty input; include the final full window.
