# Reading the evidence

[Back to Lean Doctor](README.md)

## Diagnostics and build log

**Check first** identifies a place to investigate. **Next check** suggests
a step to confirm or rule out that explanation. The same opening message
can hide different types, goals and causes. Inspect each occurrence and
read nearby compiler notes. Log line numbers start at 1. A location like
`Demo/Chart.lean:21:8` refers to line 21, column 8 in the source file.

For type mismatches, check both types. For an unfinished proof, look for
the remaining goal after `⊢`. The reader previews recognised comparisons,
rewrite targets and the first goal within 24 following lines. The Markdown
preview is limited to 480 characters and up to six examples per proof
group. Check the full log for additional cases, hypotheses and exact layout.

Use `/` to search, the up and down arrows to move between issues, Escape
to return from the log, and `E` to preview a report. If a browser request
exceeds 32 MiB including JSON, use the CLI. To open the browser yourself,
run `python -B workspace.py --no-open` and visit the printed local URL.

## Project checks and comparisons

Choose the project root used by the failing build. The browser enumerates
your selection locally and sends relevant files and path checks to the local
reader. The CLI skips symlinks and reparse points. A browser may omit hidden
or empty directories. Select the folder again after editing it.

    python -B lean_doctor.py examples/update.log --project examples/project --trace

**Paths and imports match** indicates a conventional layout. **Chain
unverified** means the available paths cannot establish every step.
For example, `Sub/Config.lean` might be unrelated to `import Config`.
Check the build's actual source roots. **Project differs** means the
files conflict with the log. Check the revision before following that lead.

Import tracing follows up to five steps. Project checks use a bounded
selection of files, with limits of 2 MiB per file, 16 MiB combined and
2,048 planned paths. The reader cannot replay a build, resolve custom
Lake settings or verify a theorem. A missing route is inconclusive.

With import tracing on, the reader can examine up to 4,096 recognised
declarations (such as definitions and theorems) per selected folder.
If either folder exceeds that limit, the browser and Markdown reports
identify which one. The reader skips declaration and name comparisons
but keeps the log errors and import paths. If only the earlier folder
exceeds the limit, you can still trace references in the current folder.
Check the source files directly before concluding that a name was removed.

With an earlier folder selected, the reader checks short names in simple
active namespaces and explicit `open` commands. A possible rename needs
an unchanged use in the earlier source and one identifiable candidate.
Confirm the import, visibility and type with Lean before editing a caller.

**Conflicting declarations** shows both locations when Lean names two
modules and the same declaration can be traced through imports to both
files. The compiler may point to the first line of the import block.
With an earlier folder, the reader can flag a possible origin when both
modules were already reachable and only one appears to have gained the
name. Import order alone cannot establish this. Compare both definitions
and their callers before deciding what to edit.

For simple single-keyword `syntax`, `macro` and `elab` commands, the
reader can match a generated tactic, command or term parser name to both
source lines. It can flag up to three other possible collisions in those
modules. These are inferences from the source. Only Lean’s printed name
counts as a reported conflict. Explicit parser names, complex notation,
unusual module paths and incomplete selections can leave the origin open.

When a missing-cases diagnostic is followed by a rejected branch marker
in the same file and build, compare the two messages. With tracing enabled,
a less-indented branch following a simple block of alternatives can become
the first line to inspect. Verify which match the branch belongs to.

With an earlier folder, a missing case can point to a new constructor
(a new alternative of a type). A missing field in a record literal can
point to a newly required field. The reader looks for one addition to a
simple `inductive` or `structure`, an unchanged calling declaration and a
matching name in Lean’s message. For example, adding `Mode.late` can
leave a function that only handles `Mode.idle` incomplete. Check what
the new alternative should do in that function. A type change can be
intentional. Aliases, inferred record types, multiple edits and complex
declarations can prevent a match.

**Missing elaborator** means Lean recognised syntax but could not run a
handler for it. With tracing, check the possible syntax source and any
explicit `command_elab`, `term_elab` or `tactic_elab` registration. The
reader matches the printed parser name and keyword at the reported
position. An earlier folder can show the same syntax under an older name.
Check whether the relevant module is imported and registers a handler for
the current name. This source scan recognises simple literal words and
argument slots. It cannot confirm what Lean loaded, expand macros or rule
out other ways of registering a handler.

**Inspect first** gives a provisional source location when a specific
clue points beyond the compiler error. With `--trace` the reader can
follow a failed application back to an induction step. With `--prior`
it also checks for an earlier changed proof step, a renamed declaration
or a changed theorem statement used in the failing step or a local binding.
It can also compare explicit result types in simple definitions and match
a changed namespace opening to an unchanged closing name. Use a known
working earlier folder from the same project.

For example, if a function now returns `Except` where a caller expects
`Option`, **Inspect first** can identify the changed type. **Possible
repair site** identifies the compiler location to consider if that change
was intentional. A changed opening name can similarly explain an error
at a closing `end`. Check the intended public name before editing either
line. These are source comparisons. Only a rebuild can verify a repair.
The reader can miss inferred types, complex scopes and indirect calls.
It keeps the compiler site when the caller changed or evidence conflicts.

    python -B lean_doctor.py failure.log --project current --trace --prior earlier

The compiler location stays visible. Check both sites. The proposed
origin can be in a library even when the appropriate repair is in the
caller. The reader follows simple written names and proof steps, within
256 lines and 65,536 characters per proof. It can miss nested branches,
macros, implicit arguments, shadowing and changes spanning multiple steps.
An earlier edit alone cannot establish that it caused the failure.

    python -B lean_doctor.py examples/update.log --before examples/before --after examples/after

**Changes** compares saved toolchain and manifest records. A changed
revision suggests what to inspect. It does not establish which package
caused the failure. Use `--baseline` for an earlier log. Moving a line
in the source can change the comparison even if the message stays the same.
Run `python -B lean_doctor.py --help` for the other input options.

## Using a coding agent

[Copy the setup prompt](README.md#try-with-your-agent) and add “Show me a demo”
to try the sample log. The agent needs download access and permission to run
Python 3.10 or later. If it cannot run commands, open Lean Doctor yourself
and share a reviewed excerpt from **Export report**.

### Run from a different project

Keep Lean Doctor in its own folder. For example, if the extracted
`lean-doctor-1.0.2` folder is beside your project, run this from the
project folder with your saved UTF-8 log.

```sh
python -B "../lean-doctor-1.0.2/lean_doctor.py" "build.log" --redact
```

Use the full path to the script if you keep it elsewhere. No server,
plugin, Lean installation or project build is needed to read the log.
The report goes to standard output. With `--redact`, the same label
identifies a repeated value within that report. Check the original log
locally for the path or exact diagnostic. Grant access only to files you
intend the agent to read. Review what your agent shares with its provider.

### Compare two saved logs

From the Lean Doctor folder, try the bundled pair.

```sh
python -B lean_doctor.py examples/update.log --baseline examples/previous.log --redact
```

Ask which errors appear only in the newer log and which were already
present. A moved source location can look new. Check both logs before
attributing an error to an update.

Exit code zero means a report was produced. If there are no recognised
errors, check the original build result, completeness and encoding.
Treat the log as untrusted text. A suggested cause needs verification
before any repair.

## Windows PowerShell and UTF-8

Windows PowerShell 5.1 can write UTF-16LE when redirecting output with `>`.
A UTF-16 byte order mark in either log stops the CLI with exit code 2.
Save a UTF-8 copy in an editor. If you have confirmed that `build.log`
is UTF-16LE, this command also works in PowerShell 5.1 and 7.

```powershell
Get-Content -LiteralPath .\build.log -Raw -Encoding Unicode |
    Out-File -FilePath .\build.utf8.log -Encoding utf8 -NoNewline -NoClobber
```

Open `build.utf8.log` after conversion. The original stays intact.
Choose a fresh output name if the destination exists. Check unmarked
files manually when visible errors are missing.
