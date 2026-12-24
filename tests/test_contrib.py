"""What ships beside the tool: the scheduler units, the example config, the launchers.

A unit file with someone's home folder written into it works on one machine only. These tests read every
shipped file for that, and let systemd and plistlib parse the units.
"""
import ast
import json
import os
import pathlib
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from support import REPO

SYSTEMD = sorted((REPO / 'contrib' / 'systemd').glob('*'))
PLIST = REPO / 'contrib' / 'launchd' / 'dev.gallowforge.verbatim.collect.plist'
FIXED_HOME = re.compile(r'(/home/|/Users/|/root/)\w')


def exec_line(unit):
    return next(ln.split('=', 1)[1] for ln in unit.read_text().splitlines() if ln.startswith('ExecStart='))


class SystemdUnits(unittest.TestCase):
    def test_the_four_units_are_there(self):
        self.assertEqual([p.name for p in SYSTEMD], ['verbatim-collect.service', 'verbatim-collect.timer',
                                                     'verbatim-mine.service', 'verbatim-mine.timer'])

    def test_no_unit_holds_a_fixed_home_folder(self):
        for unit in SYSTEMD:
            self.assertIsNone(FIXED_HOME.search(unit.read_text()), unit.name)

    def test_every_service_starts_a_file_that_the_repository_ships(self):
        for unit in SYSTEMD:
            if unit.suffix != '.service':
                continue
            program = exec_line(unit).split()[0]
            self.assertTrue(program.startswith('%h/verbatim/'), program)
            shipped = REPO / program.removeprefix('%h/verbatim/')
            self.assertTrue(shipped.exists(), program)
            self.assertTrue(os.access(shipped, os.X_OK), f'{shipped.name} is not executable')

    def test_every_timer_has_a_service_of_the_same_name_and_an_install_section(self):
        for unit in SYSTEMD:
            if unit.suffix != '.timer':
                continue
            self.assertTrue(unit.with_suffix('.service').exists(), unit.name)
            text = unit.read_text()
            self.assertIn('[Install]', text)
            self.assertIn('WantedBy=timers.target', text)
            self.assertIn('Persistent=true', text)

    def test_the_units_name_the_tool(self):
        for unit in SYSTEMD:
            self.assertRegex(unit.read_text(), r'(?m)^Description=Verbatim: ', unit.name)

    @unittest.skipUnless(shutil.which('systemd-analyze'), 'systemd is not on this machine')
    def test_systemd_accepts_the_units_for_a_user_with_the_repository_in_their_home(self):
        with tempfile.TemporaryDirectory(prefix='verbatim-units-') as home:
            home = pathlib.Path(home)
            units = home / '.config' / 'systemd' / 'user'
            units.mkdir(parents=True)
            (home / 'verbatim').mkdir()
            for program in ('verbatim', 'mine.py'):
                p = home / 'verbatim' / program
                p.write_text('#!/bin/sh\n')
                p.chmod(0o755)
            for unit in SYSTEMD:
                shutil.copy2(unit, units / unit.name)
            env = {k: v for k, v in os.environ.items() if k in ('PATH', 'XDG_RUNTIME_DIR', 'LANG')}
            env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'))
            r = subprocess.run(['systemd-analyze', 'verify', '--user', *[str(units / u.name) for u in SYSTEMD]],
                               capture_output=True, text=True, env=env)
        # systemd also reads the units these depend on; only what it says about ours counts here.
        about_ours = [ln for ln in r.stderr.splitlines() if 'verbatim-' in ln]
        self.assertEqual(about_ours, [])
        if r.returncode != 0:
            self.skipTest('systemd-analyze could not judge the units here: ' + (r.stderr.strip().splitlines() or ['no message'])[-1])


class LaunchdAgent(unittest.TestCase):
    def setUp(self):
        with open(PLIST, 'rb') as f:
            self.plist = plistlib.load(f)

    def test_it_is_a_property_list_launchd_can_read(self):
        self.assertEqual(self.plist['Label'], PLIST.stem)
        self.assertEqual(self.plist['StartInterval'], 3600)
        self.assertIs(self.plist['RunAtLoad'], True)

    def test_it_holds_no_fixed_home_folder(self):
        self.assertIsNone(FIXED_HOME.search(PLIST.read_text()))

    def test_the_command_runs_collect_from_the_users_own_home(self):
        shell, flag, command = self.plist['ProgramArguments']
        self.assertEqual((shell, flag), ('/bin/sh', '-c'))
        with tempfile.TemporaryDirectory(prefix='verbatim-agent-') as home:
            program = pathlib.Path(home) / 'verbatim' / 'verbatim'
            program.parent.mkdir()
            program.write_text('#!/bin/sh\necho "ran: $*"\n')
            program.chmod(0o755)
            r = subprocess.run([shell, flag, command], capture_output=True, text=True, env={'HOME': home, 'PATH': os.defpath})
        self.assertEqual(r.stdout.strip(), 'ran: collect --quiet')

    @unittest.skipUnless(shutil.which('plutil'), 'plutil is part of macOS')
    def test_plutil_accepts_it(self):
        r = subprocess.run(['plutil', '-lint', str(PLIST)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class ExampleConfig(unittest.TestCase):
    def setUp(self):
        self.text = (REPO / 'verbatim.config.example.json').read_text()
        self.config = json.loads(self.text)

    def test_it_holds_only_placeholder_values(self):
        self.assertEqual(self.config['user_name'], 'You')
        self.assertEqual(sorted(self.config['machines']), ['desktop', 'laptop', 'server'])
        self.assertIsNone(FIXED_HOME.search(self.text))
        self.assertNotRegex(self.text, r'\d+\.\d+\.\d+\.\d+')

    def test_every_key_is_one_the_tool_reads(self):
        code = (REPO / 'verbatim.py').read_text() + (REPO / 'mine.py').read_text()
        for key in list(self.config) + list(self.config['mining']):
            self.assertIn(f"'{key}'", code, f'{key} is in the example but nothing reads it')

    def test_the_hub_and_every_hostname_point_at_a_listed_machine(self):
        machines = set(self.config['machines'])
        self.assertIn(self.config['hub'], machines)
        self.assertLessEqual(set(self.config['hostnames'].values()), machines)


class Launchers(unittest.TestCase):
    def test_both_command_names_are_links_to_the_one_script(self):
        for name in ('verbatim', 'aih'):
            self.assertTrue((REPO / name).is_symlink(), name)
            self.assertEqual(os.readlink(REPO / name), 'verbatim.py')

    def test_the_scripts_can_be_run_directly(self):
        for name in ('verbatim.py', 'mine.py', 'scripts/demo-data.py'):
            path = REPO / name
            self.assertTrue(os.access(path, os.X_OK), name)
            self.assertEqual(path.read_text().splitlines()[0], '#!/usr/bin/env python3', name)

    @unittest.skipUnless(hasattr(sys, 'stdlib_module_names'), 'Python 3.9 has no list of its own modules')
    def test_nothing_but_the_standard_library_is_imported(self):
        allowed = set(sys.stdlib_module_names) | {'verbatim', 'support'}
        for path in [REPO / 'verbatim.py', REPO / 'mine.py', *sorted((REPO / 'scripts').glob('*.py')),
                     *sorted((REPO / 'tests').glob('*.py'))]:
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
                for name in names:
                    self.assertIn(name.split('.')[0], allowed, f'{path.name} imports {name}')


if __name__ == '__main__':
    unittest.main()


class MutationSandbox(unittest.TestCase):
    def test_a_changed_step_that_deletes_everything_reaches_nothing(self):
        done = subprocess.run([str(REPO / 'scripts' / 'mutation-sandbox-test.sh')], capture_output=True, text=True, encoding='utf-8')
        if done.returncode == 77:
            self.skipTest(done.stdout.strip())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stdout.count('ok: '), 4, done.stdout)
