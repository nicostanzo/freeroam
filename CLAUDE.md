# CLAUDE.md

The project instructions, valid for every AI, are in AGENTS.md:

@AGENTS.md

## Notes for Claude Code

- To use FreeRoam from Claude Code (MCP and skill), see `docs/setup.md`, section "Claude Code".
- On this machine the interpreter is `python` (Python 3.11 from the Microsoft Store). The bridge starts the hub with
  `pythonw`.
- After any change to `freeroam/*.py`: `python -m freeroam stop` before testing.
- **Commits:** never add the `Co-Authored-By: Claude …` trailer, or any other AI signature or attribution, to commits
  or PRs (user's request: Claude must not appear among the GitHub contributors).
- Personal, local-only instructions live in `CLAUDE.local.md` (git-ignored).
