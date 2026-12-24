# CLAUDE.md

Le istruzioni del progetto, valide per ogni AI, sono in AGENTS.md:

@AGENTS.md

## Note per Claude Code

- Per usare FreeRoam da Claude Code (MCP e skill) vedi `docs/setup.md`, sezione "Claude Code".
- Su questa macchina l'interprete è `python` (Python 3.11 da Microsoft Store). Il ponte avvia l'hub con `pythonw`.
- Dopo ogni modifica a `freeroam/*.py`: `python -m freeroam stop` prima di testare.
- **Commit:** non aggiungere mai il trailer `Co-Authored-By: Claude …`, né altre firme o attribuzioni AI, in commit o
  PR (richiesta dell'utente: Claude non deve comparire tra i contributor su GitHub).
