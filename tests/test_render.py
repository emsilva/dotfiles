"""Exercise the actual chezmoi renderer against isolated home directories."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

SOURCE = Path(__file__).resolve().parents[1]
NO_ATTRIBUTION = {'attribution': {'commit': '', 'pr': ''}, 'includeCoAuthoredBy': False}

class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        self.config = self.home / 'chezmoi.toml'
        self.config.write_text('[data]\ngitName = "Fixture"\ngitEmail = "fixture@example.invalid"\n')
        self.command = ['chezmoi', '--source', str(SOURCE), '--destination', str(self.home),
                        '--config', str(self.config), '--persistent-state', str(self.home / 'state.boltdb')]

    def profile(self, obj):
        target = self.home / '.config/chezmoi/machine.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(obj))
        return target

    def render(self, path):
        return subprocess.check_output(self.command + ['cat', str(self.home / path)], text=True)

    def test_claude_local_preferences_and_live_model_survive(self):
        self.profile({'manageClaude': True,
                      'claudeSettings': {'effortLevel': 'medium', 'permissions': {'defaultMode': 'default'},
                      'enabledPlugins': {'fixture@local': False}, 'model': 'stale-profile-model'}})
        target = self.home / '.claude/settings.json'
        target.parent.mkdir()
        target.write_text('{"model":"active-model"}')
        data = json.loads(self.render('.claude/settings.json'))
        self.assertEqual(data['model'], 'active-model')
        self.assertEqual(data['effortLevel'], 'medium')
        self.assertEqual(data['permissions']['defaultMode'], 'default')
        self.assertFalse(data['enabledPlugins']['fixture@local'])

    def test_claude_settings_are_co_owned_with_the_app(self):
        self.profile({'manageClaude': True, 'claudeSettings': {'permissions': {'defaultMode': 'default'}}})
        target = self.home / '.claude/settings.json'
        target.parent.mkdir()
        app_hook = [{'hooks': [{'type': 'command', 'command': 'app-hook.sh'}]}]
        # The two events the repo owned until 2026-12-07, as an earlier apply left them in the live file.
        retired = {
            'PreCompact': [{'hooks': [{
                'type': 'command', 'timeout': 5,
                'command': '$HOME/.claude/skills/session-handoff/hooks/precompact-snapshot.sh'}]}],
            'Stop': [{'hooks': [{
                'type': 'command', 'timeout': 10,
                'command': 'python3 -I ~/.claude/skills/session-handoff/scripts/relay-gate.py stop || true'}]}]}
        target.write_text(json.dumps({
            'model': 'sonnet', 'includeCoAuthoredBy': True,
            'attribution': {'commit': 'Co-Authored-By: Fixture <fixture@example.invalid>', 'pr': 'Generated'},
            'permissions': {'allow': ['Bash(ls:*)']}, 'outputStyle': 'Explanatory',
            'enabledPlugins': {'fixture@local': True, 'superpowers@claude-plugins-official': False},
            'hooks': {'SessionStart': app_hook, **retired}}))
        data = json.loads(self.render('.claude/settings.json'))
        self.assertEqual(data['model'], 'sonnet')
        self.assertIs(data['includeCoAuthoredBy'], False)
        self.assertEqual(data['attribution'], {'commit': '', 'pr': ''})
        self.assertEqual(data['permissions'], {'allow': ['Bash(ls:*)'], 'defaultMode': 'default'})
        self.assertEqual(data['outputStyle'], 'Explanatory')
        self.assertTrue(data['enabledPlugins']['fixture@local'])
        self.assertTrue(data['enabledPlugins']['superpowers@claude-plugins-official'])
        # The repo owns no hook: the app's own event survives, and the two retired events leave the live file.
        self.assertEqual(data['hooks'], {'SessionStart': app_hook})

    def test_claude_settings_in_app_key_order_are_left_untouched(self):
        self.profile({'manageClaude': True})
        target = self.home / '.claude/settings.json'
        target.parent.mkdir()
        seeded = json.loads(self.render('.claude/settings.json'))
        self.assertEqual(seeded['model'], 'opus[1m]')
        target.write_text(json.dumps(seeded, indent=2))
        subprocess.run(self.command + ['apply', str(target)], check=True, capture_output=True)
        app = dict(reversed(list(seeded.items())), permissions={'allow': ['Bash(ls:*)']})
        target.write_text(json.dumps(app, indent=4))
        self.assertEqual(self.render('.claude/settings.json'), target.read_text())
        self.assertEqual(subprocess.check_output(self.command + ['status', str(target)], text=True), '')

    def managed(self):
        return subprocess.check_output(self.command + ['managed'], text=True).splitlines()

    def apply(self):
        return subprocess.run(self.command + ['apply', '--force'], check=True, capture_output=True, text=True,
                              env={**os.environ, 'DOTFILES_SKIP_TOOLBELT': '1'}).stdout

    def status(self):
        return subprocess.check_output(self.command + ['status'], text=True)

    def test_claude_setup_is_installed_only_on_machines_that_ask_for_it(self):
        paths = ['.claude/CLAUDE.md', '.claude/settings.json', '.claude/skills/todo/SKILL.md']
        self.profile({'manageClaude': True})
        self.assertLessEqual(set(paths), set(self.managed()))
        for profile in ({}, {'manageClaude': False}, {'claudeSettings': {'effortLevel': 'medium'}}):
            with self.subTest(profile=profile):
                self.profile(profile)
                self.assertEqual([p for p in self.managed() if p.startswith('.claude/')], ['.claude/settings.json'])
                self.assertLessEqual({'.codex/AGENTS.md', '.zshrc'}, set(self.managed()))
        # Nothing else of ours is installed, so the app's own files, same names included, are never touched.
        claude = self.home / '.claude'
        claude.mkdir()
        own = {'settings.json': '{"model": "sonnet", "skipWorkflowUsageWarning": true}',
               'CLAUDE.md': 'mine', 'statusline-command.sh': 'mine'}
        for name, text in own.items():
            (claude / name).write_text(text)
        self.apply()
        files = {p.name: p.read_text() for p in claude.iterdir()}
        self.assertEqual(json.loads(files.pop('settings.json')), {**json.loads(own.pop('settings.json')), **NO_ATTRIBUTION})
        self.assertEqual(files, own)
        self.assertEqual(self.status(), '')

    def test_attribution_is_off_on_every_machine_and_nothing_else_is_enforced(self):
        self.profile({'claudeSettings': {'effortLevel': 'medium'}})
        self.assertEqual(json.loads(self.render('.claude/settings.json')), NO_ATTRIBUTION)
        target = self.home / '.claude/settings.json'
        target.parent.mkdir()
        hooks = {'Stop': [{'hooks': [{'type': 'command', 'command': 'own.sh'}]}]}
        target.write_text(json.dumps({'model': 'sonnet', 'hooks': hooks, 'includeCoAuthoredBy': True,
                                      'attribution': {'commit': 'Co-Authored-By: Fixture', 'pr': 'Generated'}}))
        self.assertEqual(json.loads(self.render('.claude/settings.json')),
                         {'model': 'sonnet', 'hooks': hooks, **NO_ATTRIBUTION})
        # Once it is off, whatever the app writes, in any order or layout, is left byte for byte.
        target.write_text(json.dumps({'theme': 'dark', **NO_ATTRIBUTION, 'hooks': hooks}, indent=3))
        self.assertEqual(self.render('.claude/settings.json'), target.read_text())

    def test_apply_returns_an_earlier_claude_setup_to_defaults_once(self):
        local = {'permissions': {'defaultMode': 'bypassPermissions'},
                 'hooks': {'SessionStart': [{'hooks': [{'type': 'command', 'command': 'machine.sh'}]}]}}
        self.profile({'manageClaude': True, 'claudeSettings': local})
        self.apply()
        claude = self.home / '.claude'
        installed = {str(p.relative_to(claude)): p.read_bytes() for p in claude.rglob('*') if p.is_file()}
        self.assertIn('skills/epic-workflow-DESIGN.md', installed)
        # What the machine gathered since: the app's own settings, a hand-made skill, a retired skill.
        settings = claude / 'settings.json'
        live = json.loads(settings.read_text())
        live['permissions']['allow'] = ['Bash(ls:*)']
        live['enabledPlugins']['own@local'] = True
        own_hook = [{'hooks': [{'type': 'command', 'command': 'own.sh'}]}]
        live['hooks'].update(Stop=[{'hooks': [{'type': 'command', 'command': 'session-handoff/relay-gate.py'}]}],
                             PreCompact=own_hook)
        settings.write_text(json.dumps(live))
        for name in ('skills/own/SKILL.md', 'skills/session-handoff/SKILL.md', 'projects/p/memory/note.md'):
            (claude / name).parent.mkdir(parents=True)
            (claude / name).write_text(name)

        self.profile({'claudeSettings': local})
        self.assertIn('reset-claude.py', self.status())
        self.assertIn('back to its defaults', self.apply())
        self.assertEqual({str(p.relative_to(claude)) for p in claude.rglob('*') if p.is_file()},
                         {'settings.json', 'skills/own/SKILL.md', 'projects/p/memory/note.md'})
        self.assertEqual(json.loads(settings.read_text()),
                         {'permissions': {'allow': ['Bash(ls:*)']}, 'enabledPlugins': {'own@local': True},
                          'hooks': {'PreCompact': own_hook}, **NO_ATTRIBUTION})
        backup, = (self.home / '.local/state/dotfiles/claude-reset').iterdir()
        self.assertEqual(backup.stat().st_mode & 0o077, 0)
        self.assertEqual(json.loads((backup / 'settings.json').read_text()), live)
        for name, content in installed.items():
            if name != 'settings.json':
                self.assertEqual((backup / name).read_bytes(), content, name)
        self.assertTrue((backup / 'skills/session-handoff/SKILL.md').is_file())
        # Done for good: a CLAUDE.md written afterwards is the owner's and survives every later apply.
        (claude / 'CLAUDE.md').write_text('new')
        self.assertEqual(self.status(), '')
        self.apply()
        self.assertEqual((claude / 'CLAUDE.md').read_text(), 'new')

    def test_codex_keeps_only_the_attribution_rule_and_loses_the_retired_agents(self):
        codex = self.home / '.codex'
        (codex / 'agents').mkdir(parents=True)
        (codex / 'AGENTS.md').write_text('an earlier doctrine file')
        for name in ('ship_explorer', 'ship_reviewer', 'ship_worker', 'own'):
            (codex / 'agents' / f'{name}.toml').write_text(name)
        own = {'config.toml': 'model = "own"', 'auth.json': '{}'}
        for name, text in own.items():
            (codex / name).write_text(text)
        self.apply()
        self.assertEqual([p.name for p in (codex / 'agents').iterdir()], ['own.toml'])
        self.assertEqual({name: (codex / name).read_text() for name in own}, own)
        text = (codex / 'AGENTS.md').read_text()
        self.assertEqual([line for line in text.splitlines() if line.startswith('## ')], ['## Commits: no AI attribution'])
        self.assertEqual([p for p in self.managed() if p.startswith('.codex/')], ['.codex/AGENTS.md'])
        self.assertEqual(self.status(), '')

    def test_claude_reset_changes_nothing_when_live_settings_are_invalid(self):
        self.profile({'manageClaude': True})
        self.apply()
        claude = self.home / '.claude'
        (claude / 'settings.json').write_text('{broken')
        before = {p: p.read_bytes() for p in claude.rglob('*') if p.is_file()}
        self.profile({})
        with self.assertRaises(subprocess.CalledProcessError):
            self.apply()
        self.assertEqual({p: p.read_bytes() for p in claude.rglob('*') if p.is_file()}, before)
        self.assertFalse((self.home / '.local/state/dotfiles').exists())

    def test_herdr_settings_are_shared_despite_legacy_host_overrides(self):
        shared = self.render('.config/herdr/config.toml')
        self.profile({'herdr': {'theme': {'custom': {'green': '#123456'}},
                               'experimental': {'allow_nested': True},
                               'update': {'channel': 'stable'}}})
        self.assertEqual(self.render('.config/herdr/config.toml'), shared)
        data = tomllib.loads(self.render('.config/herdr/config.toml'))
        self.assertEqual(data['theme']['custom']['green'], '#a9dc76')
        self.assertEqual(data['theme']['custom']['panel_bg'], 'reset')
        self.assertNotIn('allow_nested', data['experimental'])
        self.assertEqual(data['update']['channel'], 'preview')
        self.assertIsInstance(data['advanced']['scrollback_limit_bytes'], int)
        self.assertTrue(data['session']['resume_agents_on_restore'])
        self.assertEqual(data['ui']['toast']['delivery'], 'herdr')

    def test_identity_uses_machine_profile(self):
        self.profile({'git': {'name': 'Machine Owner', 'email': 'machine@example.invalid'}})
        target = self.home / 'rendered-gitconfig'
        target.write_text(self.render('.gitconfig'))
        email = subprocess.check_output(['git', 'config', '--file', str(target), 'user.email'], text=True).strip()
        self.assertEqual(email, 'machine@example.invalid')

    def install_git_identity(self):
        managed = subprocess.check_output(self.command + ['managed'], text=True).splitlines()
        for path in ['.gitconfig'] + [p for p in managed if p.startswith('.config/git/identity-')]:
            target = self.home / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.render(path))
        self.git_env = {**os.environ, 'HOME': str(self.home), 'GIT_CONFIG_NOSYSTEM': '1',
                        'GIT_CONFIG_GLOBAL': str(self.home / '.gitconfig')}

    def git(self, repo, *args):
        return subprocess.check_output(['git', '-C', str(repo), *args],
                                       env=self.git_env, text=True, stderr=subprocess.PIPE).strip()

    def test_work_identity_follows_https_and_ssh_remotes(self):
        prefixes = ['https://github.com/', 'git@github.com:', 'ssh://git@github.com/']
        self.profile({'git': {'name': 'Owner', 'email': 'personal@example.invalid',
                             'workEmail': 'work@example.invalid',
                             'workRemotePatterns': [p + 'work-org/**' for p in prefixes]}})
        self.install_git_identity()
        repo = self.home / 'repo'
        repo.mkdir()
        self.git(repo, 'init')
        self.git(repo, 'remote', 'add', 'origin', 'https://github.com/personal/repo.git')
        self.assertEqual(self.git(repo, 'config', 'user.email'), 'personal@example.invalid')
        for prefix in prefixes:
            with self.subTest(prefix=prefix):
                self.git(repo, 'remote', 'set-url', 'origin', prefix + 'work-org/repo.git')
                self.assertIn('Owner <work@example.invalid>', self.git(repo, 'var', 'GIT_AUTHOR_IDENT'))
                self.assertIn('Owner <work@example.invalid>', self.git(repo, 'var', 'GIT_COMMITTER_IDENT'))

    def test_personal_remote_overrides_work_directory_and_worktree_inherits(self):
        work = self.home / 'work'
        self.profile({'git': {'name': 'Owner', 'email': 'personal@example.invalid',
                             'workEmail': 'work@example.invalid',
                             'workDirectories': [str(work) + '/'],
                             'personalRemotePatterns': ['https://github.com/personal/**']}})
        self.install_git_identity()
        repo = work / 'repo'
        repo.mkdir(parents=True)
        self.git(repo, 'init')
        self.assertEqual(self.git(repo, 'config', 'user.email'), 'work@example.invalid')
        self.git(repo, 'commit', '--allow-empty', '-m', 'Fixture')
        linked = self.home / 'linked'
        self.git(repo, 'worktree', 'add', '-b', 'fixture-linked', str(linked))
        self.assertEqual(self.git(linked, 'config', 'user.email'), 'work@example.invalid')
        self.git(repo, 'remote', 'add', 'origin', 'https://github.com/personal/dotfiles.git')
        for checkout in [repo, linked]:
            self.assertEqual(self.git(checkout, 'config', 'user.email'), 'personal@example.invalid')
        self.git(repo, 'config', '--local', 'user.email', 'explicit@example.invalid')
        self.assertEqual(self.git(linked, 'config', 'user.email'), 'explicit@example.invalid')

    def test_invalid_profile_refuses_render(self):
        self.profile({}).write_text('{broken')
        result = subprocess.run(self.command + ['cat', str(self.home / '.claude/settings.json')], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_invalid_live_settings_refuses_render(self):
        self.profile({'manageClaude': True})
        target = self.home / '.claude/settings.json'
        target.parent.mkdir()
        target.write_text('{broken')
        result = subprocess.run(self.command + ['cat', str(target)], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_repository_and_private_state_are_not_installed(self):
        managed = subprocess.check_output(self.command + ['managed'], text=True).splitlines()
        self.assertNotIn('.config/nvim/lazy-lock.json', managed)
        for path in managed:
            self.assertFalse(path.startswith(('tests', 'scripts', 'docs', '.config/chezmoi', '.ssh', '.codex/skills')), path)
            self.assertNotIn(path, ['Taskfile.yml', 'README.md', 'LICENSE'])

    def test_repository_tooling_is_never_managed(self):
        folders, files = ['tmp', 'scripts', 'tests', 'docs'], ['Taskfile.yml', 'README.md', 'LICENSE']
        # The real checkout may lack a directory (tmp/ is local scratch), so also render a fixture
        # source that has every tooling path next to the real ignore rules.
        fixture = self.home / 'fixture-source'
        fixture.mkdir()
        (fixture / '.chezmoiignore').write_text((SOURCE / '.chezmoiignore').read_text())
        (fixture / 'dot_fixture').write_text('managed\n')
        for name in folders:
            (fixture / name).mkdir()
            (fixture / name / 'file').write_text('tooling\n')
        for name in files:
            (fixture / name).write_text('tooling\n')
        command = [self.command[0], '--source', str(fixture), *self.command[3:]]
        for source, managed in [(SOURCE, self.command), (fixture, command)]:
            listed = subprocess.check_output(managed + ['managed'], text=True).splitlines()
            with self.subTest(source=source.name):
                self.assertEqual([p for p in listed if p.split('/')[0] in folders + files], [])
        self.assertIn('.fixture', subprocess.check_output(command + ['managed'], text=True).splitlines())

    def test_codespace_default_is_host_data(self):
        self.profile({'codespace': 'fixture-codespace'})
        shell = self.render('.zshrc')
        self.assertIn('fixture-codespace', shell)
        self.assertIn('csalive()', shell)
        subprocess.run(['zsh', '-n'], input=shell, text=True, check=True)

    def test_machine_local_shell_additions_survive_shared_config(self):
        (self.home / '.zshrc').write_text(self.render('.zshrc'))
        (self.home / '.zshrc.local').write_text('export DOTFILES_LOCAL_FIXTURE=loaded\n')
        antidote = self.home / '.antidote'
        antidote.mkdir()
        (antidote / 'antidote.zsh').write_text('antidote() { :; }\n')
        result = subprocess.run(['zsh', '-ic', 'print -r -- "LOCAL:${DOTFILES_LOCAL_FIXTURE:-missing}"'],
                                env={**os.environ, 'HOME': str(self.home), 'ZDOTDIR': str(self.home),
                                     'PATH': '/usr/bin:/bin', 'TOOLBELT_QUIET': '1'},
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('LOCAL:loaded', result.stdout)
        managed = subprocess.check_output(self.command + ['managed'], text=True).splitlines()
        self.assertNotIn('.zshrc.local', managed)

    def test_shared_herdr_config_passes_the_herdr_parser(self):
        rendered = self.render('.config/herdr/config.toml')
        self.assertIsInstance(tomllib.loads(rendered)['advanced']['scrollback_limit_bytes'], int)
        import shutil
        if shutil.which('herdr'):
            config = self.home / 'herdr.toml'
            config.write_text(rendered)
            subprocess.run(['herdr', 'config', 'check'], env={**os.environ, 'HERDR_CONFIG_PATH': str(config)}, check=True, capture_output=True)

    def test_invalid_codespace_refuses_render(self):
        self.profile({'codespace': "team's-code"})
        result = subprocess.run(self.command + ['cat', str(self.home / '.zshrc')], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

if __name__ == '__main__':
    unittest.main()
