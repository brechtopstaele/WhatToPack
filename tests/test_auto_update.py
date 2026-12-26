"""The nightly update, with a made-up GitHub, installer and system commands."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

BASH = shutil.which("bash")
SCRIPT = Path(__file__).parent.parent / "deploy" / "auto-update.sh"
pytestmark = pytest.mark.skipif(not (BASH and shutil.which("git")), reason="needs bash and git")

# Does what matters of the real installer: copy the database, change it, and fail on request
INSTALLER = """
[ "$1" = --no-pull ] || exit 9
echo "install {version}" >> "$LOG"
[ "{fails}" = early ] && exit 1
n=$(ls "$DATA/before-update" | wc -l)
cp "$DATA/packpal.sqlite" "$DATA/before-update/packpal-$((n + 1)).sqlite"
[ {version} = 1 ] || echo "data changed by {version}" > "$DATA/packpal.sqlite"
[ "{fails}" = late ] && exit 1
exit 0
"""


def git(folder, *args):
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=folder, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


class Home:
    def __init__(self, folder):
        self.github, self.app, self.data = folder / "github", folder / "app", folder / "data"
        self.state, self.log, self.checks = folder / "state", folder / "log", folder / "checks.json"
        self.bin = folder / "bin"
        self.log.touch()
        write(self.data / "packpal.sqlite", "family data\n")
        (self.data / "before-update").mkdir()
        self.command("curl", 'cat "$CHECKS"')
        self.command("systemctl", 'echo "systemctl $*" >> "$LOG"')
        self.command("runuser", 'shift 3; exec "$@"')
        self.github.mkdir()
        git(self.github, "init", "-q", "-b", "main")
        self.first = self.release(1)
        git(folder, "clone", "-q", self.github.as_posix(), self.app.as_posix())

    def command(self, name, body):
        write(self.bin / name, f"#!/bin/sh\n{body}\n")
        (self.bin / name).chmod(0o755)

    def release(self, version, fails=""):
        write(self.github / "deploy" / "install.sh", INSTALLER.format(version=version, fails=fails))
        git(self.github, "add", ".")
        git(self.github, "commit", "-q", "-m", f"Version {version}")
        self.tests()
        return git(self.github, "rev-parse", "HEAD")

    def tests(self, *runs, app="github-actions"):
        runs = runs or [("completed", "success")]
        self.checks.write_text(json.dumps({"check_runs": [
            {"name": "test", "status": s, "conclusion": c, "app": {"slug": app}} for s, c in runs]}))

    def update(self):
        env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}
        for name in ("app", "data", "state", "log", "checks"):
            env[name.upper()] = getattr(self, name).as_posix()
        return subprocess.run([BASH, SCRIPT.as_posix()], env=env, capture_output=True, text=True)

    @property
    def version(self):
        return git(self.app, "rev-parse", "HEAD")

    @property
    def database(self):
        return (self.data / "packpal.sqlite").read_text()


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path)


def test_nothing_new_leaves_the_app_alone(home):
    result = home.update()
    assert result.returncode == 0, result.stderr
    assert "Already on the newest version" in result.stdout
    assert home.log.read_text() == ""


def test_a_tested_version_is_installed(home):
    new = home.release(2)
    result = home.update()
    assert result.returncode == 0, result.stderr
    assert home.version == new
    assert home.database == "data changed by 2\n"


@pytest.mark.parametrize("runs", [
    [("completed", "failure")],
    [("completed", "cancelled")],
    [("in_progress", None)],
    [("completed", "success"), ("completed", "failure")],
])
def test_a_version_without_passed_tests_waits(home, runs):
    home.release(2)
    home.tests(*runs)
    result = home.update()
    assert result.returncode == 0, result.stderr
    assert "Skipped" in result.stdout
    assert home.version == home.first
    assert home.log.read_text() == ""


def test_only_results_from_github_itself_count(home):
    home.release(2)
    home.tests(("completed", "success"), app="another-app")
    home.update()
    assert home.version == home.first


def test_no_answer_from_github_changes_nothing(home):
    home.release(2)
    home.command("curl", "exit 22")
    assert home.update().returncode != 0
    assert home.version == home.first
    assert home.log.read_text() == ""


def test_a_broken_version_is_undone_with_its_database(home):
    home.release(2, fails="late")
    result = home.update()
    assert result.returncode == 1
    assert "Back on" in result.stderr
    assert home.version == home.first
    assert home.database == "family data\n"
    assert home.log.read_text().splitlines() == ["install 2", "systemctl stop whattopack", "install 1"]


def test_a_broken_version_is_not_tried_again_but_the_next_one_is(home):
    home.release(2, fails="late")
    home.update()
    home.log.write_text("")
    result = home.update()
    assert result.returncode == 0
    assert "did not work last time" in result.stdout
    assert home.log.read_text() == ""

    fixed = home.release(3)
    assert home.update().returncode == 0
    assert home.version == fixed


def test_a_failure_before_the_database_is_tried_again(home):
    home.release(2, fails="early")
    assert home.update().returncode == 1
    assert home.version == home.first
    assert home.database == "family data\n"
    home.log.write_text("")
    home.update()
    assert "install 2" in home.log.read_text()
