# Install the OmniCloud CLI skill

Use the same skill with Claude Code, Codex, or OpenCode to draft workload manifests, inspect Runs, and execute authorized OmniCloud operations.

## Prerequisites

Follow [Getting started](../getting-started.md) to install the CLI in the environment where the agent runs. For live work, complete browser sign-in and make the CLI available on PATH or tell the agent where the checkout's `run.sh` is. Drafting a manifest can be done locally.

Get the skill from a reviewed [OmniSat public checkout](https://github.com/DPhi-Space/omnisat-public/tree/main/skills/omnicloud-cli). Copy the whole `skills/omnicloud-cli` directory so the installed file is `omnicloud-cli/SKILL.md` under the selected skill directory.

| Client | Project skill directory | User skill directory |
| --- | --- | --- |
| Claude Code | `.claude/skills` | `~/.claude/skills` |
| Codex | `.agents/skills` | `~/.agents/skills` |
| OpenCode | `.opencode/skills` | `~/.config/opencode/skills` |

From the customer project's root, set `source_checkout` to your reviewed checkout and choose one directory from the table:

```bash
source_checkout=/absolute/path/to/omnisat-public
skill_dir=.agents/skills

if [ -e "$skill_dir/omnicloud-cli" ] || [ -L "$skill_dir/omnicloud-cli" ]; then
  printf '%s\n' 'The skill already exists. Review the installed copy before updating it.'
else
  mkdir -p "$skill_dir" &&
    cp -R "$source_checkout/skills/omnicloud-cli" "$skill_dir/"
fi
```

For a user-wide install, set `skill_dir` to the matching user directory using `"$HOME"` in place of `~` inside quotes.

## Confirm discovery

Start a new client session in the project. Invoke `/omnicloud-cli` in Claude Code or `$omnicloud-cli` in Codex. In OpenCode, ask it to load the `omnicloud-cli` skill by name. Try this prompt:

> Use the omnicloud-cli skill to draft a one-job YAML manifest that prints a message. Save it locally. Do not submit a Run.

If discovery fails, check the directory and filename, then check the client's project trust and skill settings. See [Claude Code skills](https://code.claude.com/docs/en/skills), [Codex skills](https://learn.chatgpt.com/docs/build-skills), and [OpenCode skills](https://opencode.ai/docs/skills/).

## Add project guidance

The OmniSat repository's root `AGENTS.md` gives agents working in that checkout a map of its docs and checks. In your workload project, use your own `AGENTS.md` for defaults such as the CLI location, target spacecraft, mode, and output directory. Keep secrets out of project instructions. For Claude Code setups that use `CLAUDE.md` for project guidance, add `@AGENTS.md` to that file to import the instructions. See [Claude Code project instructions](https://code.claude.com/docs/en/memory).
