# Global instructions

Personal, cross-project instructions for Codex. They apply to every repository unless a closer project `AGENTS.md` or `AGENTS.override.md` supplies more specific guidance.

## Commits: no AI attribution

- No `Co-Authored-By` line for Codex, Claude, OpenAI, or another model; no "generated with AI" trailer or tagline in commit messages or PR/MR descriptions. Write them as if I authored the work.
- Verify squash-merge messages before landing. If `gh pr merge --squash` injects an unwanted co-author stub, merge through the API with the intended verbatim message instead of accepting the generated text.
