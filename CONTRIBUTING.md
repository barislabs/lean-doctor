# Contributing to the reader

For 1.0, we welcome reproducible bug reports, privacy and accessibility
fixes, and documentation corrections. New features are on hold.

## Licence and credits

Only offer changes you have the right to contribute. Section 5 of the
[Apache License, Version 2.0](LICENSE) explains the terms for contributions
intentionally submitted for inclusion. Identify the source and licence of
any third-party material and preserve applicable notices. Keep the
[project attribution](NOTICE) with the reader. Section 4 covers
redistribution, including marking modified files and retaining relevant
notices.

## Preparing a change

1. Start from a small synthetic input. Remove private source, real account
   names, tokens and absolute paths. Use the [bug report example](BUG_REPORT.md).
2. Reproduce the error and add a focused test. Include a case where the
   reader should withhold judgement. Preserve exact log line numbers.
3. Make the smallest change that fixes the problem. Keep the browser and
   command line on the shared analysis and Markdown implementation.
   Keep saved logs inert and analysis local. Use Python 3.10-compatible
   standard-library code.
4. Run the checks below from the reader directory. For interface changes,
   also follow the [browser walkthrough](README.md#open-a-log-yourself) with the example and
   a separate synthetic log. Check keyboard return and the redacted export.
5. Describe the observed behaviour, the fix, the commands and environments
   tested and any remaining uncertainty. Credit any external material and
   explain its permitted use. Disclose material AI assistance.

## Local checks

    python -B -m unittest -v
    python -B lean_doctor.py example.log
    python -B lean_doctor.py examples/update.log --project examples/project --trace
    python -B lean_doctor.py examples/update.log --baseline examples/previous.log --redact

The first example has four error lines including the build status. The
update starts at log 3, with evidence at 4 and possible follow-on failures
at 5 and 6. These checks exercise the reader. They cannot establish that
Lean accepted a proof.
