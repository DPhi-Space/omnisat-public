"""Interactive completion presentation; shell completion retains plain tokens."""

from prompt_toolkit.completion import Completer, Completion


class CustomerCompleter(Completer):
    def __init__(self, run_ids, build_ids, *, queue_controls=False):
        self.run_ids = run_ids
        self.build_ids = build_ids
        self.queue_controls = queue_controls

    def get_completions(self, document, complete_event):
        from omnicloud_cli import command_line as cli

        text = document.text_before_cursor
        word = document.get_word_before_cursor(WORD=True)
        words = text.split()
        completed = words if text.endswith(" ") else words[:-1]
        if (
            self.queue_controls
            and completed
            and completed[0] == "queue"
            and completed[-1] == "--mode"
        ):
            candidates = ("dev", "real", "all")
        elif (
            self.queue_controls
            and len(completed) == 3
            and completed[0] == "queue"
            and completed[1] in {"list", "pause", "resume", "clear"}
        ):
            candidates = ("--mode",)
        elif self.queue_controls and completed == ["mode"]:
            candidates = ("real", "dev", "realistic")
        elif self.queue_controls and completed == ["layout"]:
            candidates = ("right",)
        elif self.queue_controls and completed == ["queue"]:
            candidates = ("list", "pause", "resume", "cancel", "clear")
        elif (
            self.queue_controls
            and len(completed) == 2
            and completed[0] == "queue"
            and completed[1] in {"list", "pause", "resume", "clear"}
        ):
            candidates = ("commands", "uplink", "downlink", "--mode")
        else:
            parser = cli._command_parser()
            for token in completed:
                actions = cli._subcommands(parser)
                if actions is None or token not in actions.choices:
                    break
                parser = actions.choices[token]
            else:
                actions = cli._subcommands(parser)
                if actions is not None:
                    groups = {}
                    for name, choice in actions.choices.items():
                        groups.setdefault(choice, []).append(name)
                    if not completed:
                        for names in (("clear", "c"), ("help", "h"), ("quit", "q")):
                            groups[names[0]] = list(names)
                    for names in groups.values():
                        if any(name.startswith(word) for name in names):
                            display = names[0]
                            if len(names) > 1:
                                display += " (" + ", ".join(names[1:]) + ")"
                            yield Completion(
                                names[0], start_position=-len(word), display=display
                            )
                    if not completed and self.queue_controls:
                        for name in ("queue", "layout", "login", "mode"):
                            if name.startswith(word):
                                yield Completion(name, start_position=-len(word))
                    return
            candidates = cli._completion_candidates(
                text, word, self.run_ids, self.build_ids
            )
        for candidate in candidates:
            if candidate.startswith(word):
                yield Completion(candidate, start_position=-len(word))
