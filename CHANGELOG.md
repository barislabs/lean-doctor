# Changes

## 1.0.2 · 24 December 2026

The lower orange square now forms a speech bubble. Together the two squares recall the colon in a source location such as `First.lean:12:4`. The app icon and printer illustration share the updated mark.

The reader, diagnostic rules and command-line reports are unchanged from 1.0.1.

## 1.0.1 · 24 December 2026

- The reader opens in the light theme. Use the moon or sun beside Help
  to switch themes. The logo and printer illustration work offline.
- An orange marker connects the selected issue to its highlighted log
  line. The build overview shows error counts by category.
- On narrow screens, package revisions appear one above the other.
  Short issue lists scroll with the rest of the page.
- The [coding agent guide](ADVANCED.md#using-a-coding-agent) includes
  a sample request, instructions for working from another folder and
  a command for comparing saved logs.

The diagnostic rules and command-line reports are unchanged from 1.0.0.

## 1.0.0 · 24 December 2026

The first reader distribution focuses on one task. Given a saved failed
build, locate the original evidence and decide what to check next.

- The reader includes the [Apache 2.0 licence](LICENSE) and [project notice](NOTICE).
- Open a UTF-8 log in the browser or run the standard-library Markdown CLI.
- Inspect repeated errors separately, including locations, diagnostic codes
  and adjacent compiler notes. Search opens the matching occurrence.
- Keep the expected and actual types, rewrite target or remaining goal in
  supported proof previews. Check short names inside active namespaces
  and match wrapped missing-object errors to the written import.
- Follow possible import failures, check selected project sources and
  compare saved logs, toolchains or package records.
- Show a provisional earlier proof step or changed theorem next to the
  original compiler location when tracing supports a specific lead.
- See which folder exceeded the 4,096-declaration limit in the browser
  and exported reports. Keep the current trace if only the earlier folder
  exceeded the limit.
- Reuse source analysis within one comparison. Each revision has a separate
  cache that expires when the comparison finishes.
- Use newly drawn interface icons, application mark and opening illustration.
- Preview a redacted report and review it before sharing.
- Recognise relative directory paths containing spaces. Reject UTF-16 byte
  order marks in current and earlier logs. Keep uncertain import links
  labelled when multiple files could explain the failure.

This selection excludes build runners, saved experiment viewing, historical
studies and automated repairs. It makes no claim about performance on unseen
failures. [Read the guide](README.md) for supported inputs and limitations.
