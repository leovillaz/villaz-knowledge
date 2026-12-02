"""Testes de troca com banco sintético e comandos systemd simulados."""
import fcntl
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SWITCH = ROOT / 'deploy/switch-release.sh'
BUILD = ROOT / 'deploy/build-release.sh'


class ReleaseBuildTests(unittest.TestCase):
    def test_build_exports_commit_and_rejects_bad_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            repo, releases, binaries = (base / name for name in ('repo', 'releases', 'bin'))
            for directory in (repo, releases, binaries):
                directory.mkdir()
            (repo / 'deploy').mkdir()
            (repo / 'tests').mkdir()
            (repo / 'tests/test_database.py').touch()
            (repo / 'deploy/requirements-lock.txt').write_text('example==1.0\n')
            (repo / 'pyproject.toml').write_text('[project]\nname = "example"\n')
            (repo / 'app.py').write_text('version = 1\n')
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
            subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c',
                            'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
            commit = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
            (repo / 'app.py').write_text('local change\n')
            fake = binaries / 'python3.12'
            fake.write_text('''#!/bin/bash
mkdir -p "$3/bin"
cat > "$3/bin/python" <<'SH'
#!/bin/bash
if [[ $1 == -c ]]; then echo example; fi
exit 0
SH
chmod +x "$3/bin/python"
''')
            fake.chmod(0o755)
            env = dict(os.environ, PATH=f'{binaries}:{os.environ["PATH"]}')
            def run(commit_arg, destination):
                return subprocess.run(['bash', str(BUILD), commit_arg, str(destination)], cwd=repo,
                                      env=env, text=True, capture_output=True, timeout=15)
            self.assertNotEqual(run('HEAD', releases).returncode, 0)
            self.assertNotEqual(run(commit, base / 'missing').returncode, 0)
            result = run(commit, releases)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((releases / commit / 'app.py').read_text(), 'version = 1\n')
            self.assertEqual((releases / commit / '.release-commit').read_text().strip(), commit)
            self.assertNotEqual(run(commit, releases).returncode, 0)
            (repo / '.gitattributes').write_text('app.py export-ignore\n')
            subprocess.run(['git', '-C', str(repo), 'add', '.gitattributes'], check=True)
            subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c',
                            'user.email=fixture@example.invalid', 'commit', '-qm', 'ignore'], check=True)
            ignored = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
            self.assertNotEqual(run(ignored, releases).returncode, 0)
            self.assertFalse((releases / ignored).exists())


class ReleaseSwitchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'app'
        self.releases = self.root / 'releases'
        self.releases.mkdir(parents=True)
        self.backup = self.base / 'backups'
        self.backup.mkdir()
        (self.backup / '.backup.lock').touch()
        self.database = self.base / 'synthetic.sqlite3'
        with sqlite3.connect(self.database) as db:
            db.execute('PRAGMA user_version=3')
            db.execute('CREATE TABLE marker (value TEXT)')
            db.execute("INSERT INTO marker VALUES ('preservado')")
        self.old = self.make_release('a' * 40, 3)
        self.new = self.make_release('b' * 40, 3)
        (self.root / 'current').symlink_to(self.old)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        self.log = self.base / 'calls'
        self.command('systemctl', '''#!/bin/bash
echo "$*" >> "$LOG"
if [[ $1 == show && $2 == -p ]]; then
    if [[ -n ${SEEN:-} ]]; then
        flock -n "$BACKUP_LOCK" true || exit 9
        if [[ ! -e "$SEEN" ]]; then touch "$SEEN"; echo active; exit 0; fi
    fi
    echo inactive; exit 0
fi
if [[ $1 == show ]]; then
    unit=$2; property=$4
    case "$property" in
        WorkingDirectory) echo "$APP_ROOT/current" ;;
        EnvironmentFiles) echo ;;
        User) echo service-user ;;
        Environment) if [[ $unit == villaz-knowledge.service ]]; then echo "VILLAZ_DATABASE=$APP_DB PYTHONPATH=$APP_ROOT/current/src"; else echo "PYTHONPATH=$APP_ROOT/current/src"; fi ;;
        Unit) echo villaz-backup.service ;;
        ExecStart) if [[ $unit == villaz-knowledge.service ]]; then
            echo "{ path=$APP_ROOT/current/.venv/bin/streamlit ; argv[]=$APP_ROOT/current/.venv/bin/streamlit run $APP_ROOT/current/app.py --server.address=127.0.0.1 --server.port=8503 --server.headless=true --browser.gatherUsageStats=false ; }"
        else
            echo "{ path=$APP_ROOT/current/.venv/bin/python ; argv[]=$APP_ROOT/current/.venv/bin/python -m villaz_knowledge.backup --database $APP_DB --directory $APP_BACKUP --fingerprint fingerprint --identity identity --mount / ; }"
        fi ;;
    esac
fi
''')
        self.command('curl', '#!/bin/bash\n[[ ! -e "$FAIL_HEALTH" ]] && echo ok\n')
        self.command('sleep', '#!/bin/bash\nexit 0\n')
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}', LOG=str(self.log),
                        FAIL_HEALTH=str(self.base / 'fail'), APP_ROOT=str(self.root),
                        APP_DB=str(self.database), APP_BACKUP=str(self.backup))

    def command(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def make_release(self, name, version):
        release = self.releases / name
        (release / '.venv/bin').mkdir(parents=True)
        (release / '.venv/bin/python').symlink_to(sys.executable)
        package = release / 'src/villaz_knowledge'
        package.mkdir(parents=True)
        (package / '__init__.py').touch()
        (package / 'database.py').write_text(f'SCHEMA_VERSION = {version}\n')
        (release / 'app.py').touch()
        (release / '.release-commit').write_text(name + '\n')
        return release

    def run_switch(self, target=None, database=None):
        return subprocess.run(['bash', str(SWITCH), str(self.root), str(target or self.new),
                               str(database or self.database), str(self.backup)],
                              env=self.env, text=True, capture_output=True, timeout=15)

    def assert_preserved(self):
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT value FROM marker').fetchone()[0], 'preservado')
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 3)

    def test_success_and_explicit_rollback(self):
        self.assertEqual(self.run_switch().returncode, 0)
        self.assertEqual((self.root / 'current').resolve(), self.new)
        self.assertEqual(self.run_switch(self.old).returncode, 0)
        self.assertEqual((self.root / 'current').resolve(), self.old)
        self.assertIn('start villaz-backup.timer', self.log.read_text())
        self.assert_preserved()

    def test_incompatible_schema_rejected_and_timer_restored(self):
        (self.new / 'src/villaz_knowledge/database.py').write_text('SCHEMA_VERSION = 4\n')
        self.assertNotEqual(self.run_switch().returncode, 0)
        self.assertEqual((self.root / 'current').resolve(), self.old)
        self.assertIn('start villaz-backup.timer', self.log.read_text())
        self.assertNotIn('stop villaz-knowledge.service', self.log.read_text())
        self.assert_preserved()

    def test_failed_health_rolls_back_and_restores_timer(self):
        (self.base / 'fail').touch()
        result = self.run_switch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Falha de saúde da release anterior', result.stderr)
        self.assertEqual((self.root / 'current').resolve(), self.old)
        self.assertIn('restart villaz-knowledge.service', self.log.read_text())
        self.assertIn('start villaz-backup.timer', self.log.read_text())
        self.assert_preserved()

    def test_health_is_checked_after_restoring_previous_release(self):
        self.command('curl', '''#!/bin/bash
echo "$(readlink -f "$APP_ROOT/current")" >> "$LOG"
[[ $(readlink -f "$APP_ROOT/current") == "$EXPECTED_OLD" ]] && echo ok
''')
        self.env['EXPECTED_OLD'] = str(self.old)
        result = self.run_switch()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('Falha de saúde da release anterior', result.stderr)
        self.assertIn(str(self.old), self.log.read_text())
        self.assertEqual((self.root / 'current').resolve(), self.old)

    def test_failure_between_stop_and_link_change_starts_old_release(self):
        self.command('mv', '#!/bin/bash\nexit 1\n')
        result = self.run_switch()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / 'current').resolve(), self.old)
        self.assertIn('restart villaz-knowledge.service', self.log.read_text())
        self.assertIn('start villaz-backup.timer', self.log.read_text())

    def test_busy_backup_lock_prevents_switch(self):
        with (self.backup / '.backup.lock').open('r+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(self.run_switch().returncode, 0)
        self.assertEqual((self.root / 'current').resolve(), self.old)
        self.assertIn('start villaz-backup.timer', self.log.read_text())
        self.assert_preserved()

    def test_running_backup_finishes_before_lock_is_taken(self):
        self.env['BACKUP_LOCK'] = str(self.backup / '.backup.lock')
        self.env['SEEN'] = str(self.base / 'seen')
        self.assertEqual(self.run_switch().returncode, 0)
        self.assertTrue((self.base / 'seen').exists())
        self.assertIn('start villaz-backup.timer', self.log.read_text())
        self.assert_preserved()

    def test_rejects_incomplete_release_and_service_mismatch(self):
        (self.new / '.release-commit').unlink()
        self.assertNotEqual(self.run_switch().returncode, 0)
        (self.new / '.release-commit').write_text(self.new.name + '\n')
        self.env['APP_DB'] = str(self.base / 'other.sqlite3')
        self.assertNotEqual(self.run_switch().returncode, 0)
        self.env['APP_DB'] = str(self.database)
        self.env['APP_BACKUP'] = str(self.base / 'other-backup')
        self.assertNotEqual(self.run_switch().returncode, 0)
        self.assertEqual((self.root / 'current').resolve(), self.old)
        self.assertNotIn('stop villaz-backup.timer', self.log.read_text())

    def test_invalid_paths_rejected(self):
        outside = self.base / 'outside'
        outside.symlink_to(self.new, target_is_directory=True)
        self.assertNotEqual(self.run_switch(outside).returncode, 0)
        self.assertNotEqual(self.run_switch(database=self.base / 'absent').returncode, 0)
        self.assertEqual((self.root / 'current').resolve(), self.old)
        self.assert_preserved()


if __name__ == '__main__':
    unittest.main()
