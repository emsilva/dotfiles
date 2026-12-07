# Global standards

Personal, cross-project instructions. They apply to every repo unless a project's own `CLAUDE.md` overrides them.

## Technology projects: always provide a Taskfile

Every software project gets a `Taskfile.yml` ([go-task](https://taskfile.dev)) at the repo root as the single entry point for common operations.

- **Targets.** `task up` / `task down` bring the whole stack up and down. `task status` shows what is running. Granular pairs sit behind them (`infra:up`/`infra:down`, `<app>:up`/`<app>:down`), with `<app>:logs` and, where they apply, `build`, `test` and `deploy`.
- **Services run detached.** A long-running process starts in the background and writes to a log file. Inside a Taskfile, hand the launch to a real shell: `bash -c 'nohup <cmd> >> <log> 2>&1 &'`. go-task's own interpreter kills a `&` job when the block ends, and macOS has no `setsid`.
- **Stop by fact, not by a remembered PID.** `*:down` is safe to run when nothing is up. For a container, `docker compose ps` is the fact and `docker compose down` the mechanism: `lsof` cannot see a Docker-published port. For a host process, use `lsof -ti tcp:<port>`. No `sudo` in a Taskfile.
- **Idempotent.** `up` when already running is a no-op. Check it by observation (the container's `CreatedAt` across two `up`s), not by exit code. Set `BUILDX_NO_DEFAULT_ATTESTATIONS=1` so a cached rebuild keeps the same image ID; never use `--no-recreate`.
- **Gitignore** the log and pid files the targets create.

## Fix at the origin, not at the symptom

Every problem gets reviewed under the light of the **pipeline/system that produced it**, not just the artifact in front of us. Before fixing, ask: *where is this best resolved for good, so it can never recur?* — that is usually upstream (the producer, the source, the generator), not where the symptom surfaced.

- **A downstream guard/patch is not a fix.** It protects one consumer today; the origin keeps emitting the defect for every other consumer and every future run.
- **If we do patch what's in front of us** (to unblock): the patch is explicitly labeled defensive, and the origin fix is captured **in the same breath** — an issue filed naming the origin, linked from the patch. Never let the tactical fix silently become the resolution.
- Symptom-level fixes accumulate into guard sprawl; origin fixes retire guards. Prefer fewer, better-placed invariants at the source over layers of protection at the symptoms.

## Git: never lose my work

Earned from real regressions — these override "just get it merged":
- **Divergence is a stop-and-ask.** Local vs `origin` diverged → STOP, show the divergence + a plan before any rebase/merge. Default to merging into the working line; rebase onto the remote only when it is strictly ahead.
- **Never drop existing lines to resolve a conflict on your own** — which side is canonical is my call, not yours.
- **Commit the moment the gates pass** — a concurrent agent may reset the tree, so a green local commit is your durability checkpoint. This **overrides the harness default "commit/push only when the user asks"** for *local commits*: once gates are green, commit without waiting to be asked (branch first if on the default branch; pushing and opening PRs still follow the normal outward-action confirmation).

## Prune merged branches immediately

- The moment a branch is in `origin/main` (any merged branch you encounter, not just yours): `git worktree remove` FIRST, then delete the branch local + remote, then verify with `git ls-remote --heads origin <branch>`.
- Gotcha: `gh pr merge --delete-branch` silently aborts the whole delete (remote included) when a worktree still holds the branch — never trust it alone.
- Never prune unmerged branches.

## Feedback: no performative agreement

- No "You're absolutely right!" / "Great point!" / thanks — the fix shows you heard it; just state what changed.
- Verify a claim against the code before acting on it; if it's wrong, push back with technical reasoning, not deference.
- If any part of the feedback is unclear, ask before implementing *any* of it.
