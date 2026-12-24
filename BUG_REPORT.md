# Reporting a reader problem

Describe the smallest case that demonstrates the problem. Include your
reader revision, operating system, Python version, browser or shell where
relevant, log encoding and Lean version if known. Explain what you expected
and what you saw. Mention any earlier log, project or snapshots you supplied.

## Worked example of a previously fixed problem

**Title** — Searching for the second type mismatch opens the first one.

**Environment** — Before the 1.0 search correction, Windows, Python 3.14.3,
Chrome, UTF-8, pasted synthetic text. No project or comparison files.

    error: Demo/Chart.lean:15:8: Type mismatch
      samplePoint
    error: Demo/Chart.lean:21:8: Type mismatch
      origin

**Steps**

1. Choose **Paste output**, paste the four lines and select **Analyse log**.
2. Open issue search with `/`, enter `origin` and select the result.
3. Choose **View in build log**.

**Expected** — The matching error opens at log 3. Escape returns to the
second occurrence.

**Observed on the affected reader** — Log 1 opened instead. Selecting
the second occurrence manually reached log 3.

## Before sharing

Use invented examples where possible. Review redacted text for remaining
identifiers and context. Never include private proofs, secrets, access
tokens, private repository URLs or an entire project folder.

[Return to the contribution guide](CONTRIBUTING.md)
