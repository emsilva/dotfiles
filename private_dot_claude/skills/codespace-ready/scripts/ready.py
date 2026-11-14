#!/usr/bin/env python3
"""Is this project ready to move to a Codespace? Read-only Git checks, run before any packing.

A Codespace is created from the GitHub default branch, and `task work` exists only in a checkout
whose branch carries the devcontainer setup. Exit 0: ready. Exit 1: not ready (each FAIL names the
one fix). Exit 2: could not check.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

MARKER = '# devcontainer-setup:work-tasks begin'
SETUP_FILES = '.devcontainer/'
TASKFILES = ('Taskfile.yml', 'Taskfile.yaml', 'taskfile.yml', 'taskfile.yaml',
             'Taskfile.dist.yml', 'Taskfile.dist.yaml', 'taskfile.dist.yml', 'taskfile.dist.yaml')


def git(repo, *args):
    result = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def remote_default(top):
    """(branch, sha, source) of origin's default branch: from GitHub, else from the last fetch."""
    listing = git(top, 'ls-remote', '--symref', 'origin', 'HEAD')
    if listing:
        lines = listing.splitlines()
        ref = next((line.split()[1] for line in lines if line.startswith('ref: ')), None)
        sha = next((line.split()[0] for line in lines if not line.startswith('ref: ')), None)
        if ref and sha:
            return ref.removeprefix('refs/heads/'), sha, 'GitHub'
    ref = git(top, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
    sha = git(top, 'rev-parse', ref) if ref else None
    if ref and sha:
        return ref.removeprefix('origin/'), sha, 'the last fetch (GitHub did not answer)'
    return None


def project_files(top, commit):
    """Paths tracked at commit, without the setup's own files: the same on both sides once a setup has landed."""
    # Raw bytes split on NUL: a quoted, stripped or decoded listing would change real file names.
    result = subprocess.run(['git', '-C', str(top), 'ls-tree', '-r', '--name-only', '-z', commit],
                            capture_output=True)
    listed = result.stdout if result.returncode == 0 else b''
    return {path for path in listed.split(b'\0') if path and not path.startswith(SETUP_FILES.encode())}


def setup_on(top, commit):
    """Whether commit carries the generator's managed config and its work-task block."""
    config = git(top, 'show', f'{commit}:.devcontainer/devcontainer.json')
    try:
        managed = 'devcontainerSetup' in json.loads(config or '{}').get('customizations', {})
    except ValueError:
        managed = False
    tasks = any(MARKER in (git(top, 'show', f'{commit}:{name}') or '') for name in TASKFILES)
    return managed and tasks


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--repo', default='.', help='any checkout or worktree of the project')
    parser.add_argument('--ref', help='check this commit instead of the default branch tip (for testing)')
    args = parser.parse_args()
    top = git(args.repo, 'rev-parse', '--show-toplevel')
    if not top:
        print(f'could not check: {args.repo} is not a Git checkout')
        return 2
    worktrees = git(top, 'worktree', 'list', '--porcelain') or ''
    main_tree = Path(worktrees.splitlines()[0].split(' ', 1)[1]) if worktrees else Path(top)
    url = git(top, 'config', '--get', 'remote.origin.url') or ''
    if 'github.com' not in url:
        print('FAIL  GitHub origin: none. A Codespace needs the code on GitHub. Create the repo and push first.')
        return 1
    found = remote_default(top)
    if not found:
        print('could not check: no default branch from GitHub or from the last fetch. Run git fetch origin.')
        return 2
    default, tip, source = found
    if args.ref:
        tip, source = git(top, 'rev-parse', args.ref), f'--ref {args.ref}'
    if not tip or git(top, 'cat-file', '-e', tip + '^{commit}') is None:
        print(f'could not check: origin/{default} moved since the last fetch. '
              f'Run git -C {top} fetch origin, then run this again.')
        return 2
    print(f'Default branch: {default} at {tip[:12]} (from {source})')
    failed = False

    branch = git(top, 'branch', '--show-current') or 'detached HEAD'
    if git(top, 'merge-base', '--is-ancestor', 'HEAD', tip) is not None:
        print(f'ok    Code on {default}: {default} already holds every commit of {branch}.')
    else:
        here, there = project_files(top, 'HEAD'), project_files(top, tip)
        held = len(here & there)
        if here and held * 2 < len(here):
            failed = True
            print(f'FAIL  Code on {default}: {default} holds {held} of the {len(here)} files tracked on {branch}. '
                  f'The Codespace would hold almost none of this project. Merge the project into {default} first '
                  f'(a pull request from the branch that holds it), then set up.')
        else:
            ahead = git(top, 'rev-list', '--count', f'{tip}..HEAD') or '?'
            print(f'ok    Code on {default}: it holds {held} of the {len(here)} files tracked on {branch}; '
                  f'{ahead} commits on {branch} are not on {default} (push or bundle them, step 4).')

    if setup_on(top, tip):
        print(f'ok    Setup on {default}: the managed devcontainer and its work tasks are there.')
    else:
        failed = True
        print(f'FAIL  Setup on {default}: missing. With the code on {default}, run the devcontainer setup '
              f'(the install one-liner, or task devcontainer:setup) from {main_tree}.')

    main_branch = git(main_tree, 'branch', '--show-current') or 'detached HEAD'
    if any(MARKER in (Path(main_tree, name).read_text(errors='replace') if Path(main_tree, name).is_file() else '')
           for name in TASKFILES):
        behind = git(main_tree, 'rev-list', '--count', f'HEAD..{tip}') or '?'
        print(f'ok    task work: the main checkout {main_tree} is on {main_branch}, which has the work tasks; '
              f'{behind} commits behind {default}.')
    elif main_branch == default:
        failed = True
        print(f'FAIL  task work: the main checkout {main_tree} is on {default} but has no work tasks. Once the '
              f'setup is on {default}: git -C {main_tree} pull --ff-only')
    else:
        failed = True
        print(f'FAIL  task work: the main checkout {main_tree} is on {main_branch}, which has no work tasks, so '
              f'task work does not exist there. Put it on {default}: git -C {main_tree} switch {default} && '
              f'git -C {main_tree} pull --ff-only (or merge {default} into {main_branch}).')

    if not failed:
        print(f'Next: run task work </dev/null in {main_tree} and copy its first lines (the paired Codespace, '
              f'or none) into the report.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
