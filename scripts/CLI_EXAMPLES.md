# CLI output examples

Generate the documentation's fictional examples from the actual CLI renderers:

```sh
uv run python scripts/render_cli_examples.py
uv run python scripts/render_cli_examples.py --check
```

The generator makes no network requests and never uses real credentials. Data
and command lines live in `cli_output_fixtures.py`. Edit those inputs rather
than the generated `docs/_partials/cli-output/_*.md` files. The check command
compares expected output in memory and exits nonzero if a partial is missing or
stale; it does not write files. Run it when changing CLI output.

Mark shell invocations with `one_shot=True` and place global options before
the command. The renderer parses these with the top-level CLI parser. Other
fixtures default to the interactive prompt and its command grammar.

Examples use 180 columns, or 240 for wide reservation tables and Statements,
without ANSI sequences. Excerpts call the same section renderer as the full
command and explicitly identify omitted output. Queue errors exercise the
real queue handler with a local session stub; transfer snapshots use the real
footer formatter. No feature is validated by rendering its example.

Admission validity is evaluated using a fixed example clock at 2026-11-05
10:00 UTC, so regeneration does not change examples as wall-clock time advances.

The shared customer reference is `docs/reference/cli-output.md`. Import partials
beside the relevant explanation or link to the exact shared reference section
when repeating a format elsewhere. Keep generated partial filenames prefixed
with `_` so Docusaurus treats them as includes rather than separate pages.
