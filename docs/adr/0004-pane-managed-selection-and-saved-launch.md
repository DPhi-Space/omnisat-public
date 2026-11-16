# Pane-managed selection and saved launch

## Decision

The full-screen CLI owns text selection within Commands and Responses. A drag
stays in its originating pane, highlights visible text, and copies on release.
Escape and resize cancel. Password fields, outer borders and the footer are
excluded. Clipboard subprocesses receive plain UTF-8 text through stdin.

Freeze only the selected pane's presentation during dragging. Workers continue
collecting results; reconcile presentation updates after release. Reuse the
response line index and highlight only requested visible lines. Edge scrolling
is limited to one line per 100 ms; wheel events move three lines during a drag.

Setup saves one nonsecret login in owner-only `config/client.local.json`, using
the existing CLI configuration schema. The repository launcher uses that file;
setup and later launches start in REAL. Runtime mode changes share one setter
between portable `mode` commands and the existing Ctrl-Space binding. Captured
operation modes and the six independent queues remain unchanged.

## Trade-off

Native terminal selection needs no clipboard dependency, but dragging across a
split screen can mix panes, borders, input and a changing output stream. Owning
the selection gives reliable pane boundaries and copy-on-release, at the cost
of mouse capture, a brief pause in one pane's presentation, and platform
clipboard utilities. Inline sessions retain native terminal selection.

The renderer's visible mouse-handler raster is wrapped after each render so
release is captured even over another pane or the footer. Coordinate mapping
uses prompt-toolkit's window render information; PTY tests cover this integration.

One saved login avoids repeating username and tenant without retaining secrets
or adding profile management. It is explicitly replaced on setup and retained
on uninstall, alongside repository files. A session mode change never writes it.

## Verification

Unit and PTY checks cover both panes, Unicode and table content, release capture,
scrolling, cancellation, resize, password exclusion, live results, clipboard
errors, saved launch and mode changes during active operations. The 20,000-line
PTY benchmark checks navigation latency and rejects history rescans. Clipboard
backend tests use mocks or a substitute subprocess; native macOS, Wayland and
X11 desktop clipboard validation remains outstanding.
