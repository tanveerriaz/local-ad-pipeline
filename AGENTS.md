# Notes for coding agents

- The full playbook for running this pipeline is `skill/SKILL.md`. Read it before changing `run.py` or the node pack.
- Never commit project files, renders, music or model weights (`.gitignore` covers them). Example content stays neutral and unbranded.

## Documentation standard

`README.md`, `DESIGN.md` and `docs/**` follow the **lively-docs** standard:
badges → hero screenshot → Mermaid architecture → copy-pasteable quick start →
commands table → constraints. Real screenshots only (`docs/images/`), never
fabricated badges or images. When you change a feature, update its README
section in the same commit. Claude Code: invoke the `lively-docs` skill.
Other agents: follow this section.
