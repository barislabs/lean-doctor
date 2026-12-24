# Project and example credits

Baris Ari · BarisLabs · [Project notice](NOTICE) · [Apache 2.0](LICENSE)

Baris directed the project and set its scope. AI coding agents assisted
with implementation, documentation, regression tests and evaluation.
Lean Doctor is an independent tool for reading saved Lean and Lake output.
The Lean and Mathlib projects have not been asked to endorse it.

## What accompanies the reader

- The Python reader, Windows launcher and local web interface are maintained
  in this project. Python and the browser are supplied by the user.
- An AI coding agent wrote the SVG paths for the application mark, opening
  illustration and 28 interface icons for Lean Doctor. The interface uses
  system fonts and includes no third-party icon collection.
- `example.log` demonstrates repeated errors. The update and previous
  logs, before and after snapshots and project tree are synthetic. Demo
  and Atlas illustrate a missing file and a revision change. The repeated
  revision digits and `example.invalid` addresses are placeholders.
- The tiny `Draw.lean` file under the example's hidden `.lake` directory
  is part of that demonstration. It represents a neighbouring file in a
  fictional package. The project contains intentional failures and is
  intended for static inspection.
- The tests use constructed inputs, including dummy paths, account names
  and credentials in checks of redacted output.

[Lean](https://github.com/leanprover/lean4) provides the compiler and Lake
build tool whose messages the reader recognises. [Mathlib](https://github.com/leanprover-community/mathlib4)
is a separate Lean library. Their names, toolchain identifiers and diagnostic
formats identify the software being discussed. This selection includes
no copies of their distributions, upstream checkouts or build caches.

[Return to the reader guide](README.md)
