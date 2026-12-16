"""Exercise the profile CLI in disposable homes, without starting any agents."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import runpy
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

SCRIPT = Path(__file__).resolve().with_name("profile.py")
ROOT = SCRIPT.parents[1]


class ProfileTest(unittest.TestCase):
    def setUp(self):
        cache = Path.home() / ".cache" / "agents"
        cache.mkdir(parents=True, exist_ok=True)
        scratch = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name) / "profile with spaces"

    def cli(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-IB", SCRIPT, "--home", self.home, *args],
            cwd=self.home.parent, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def test_preview_install_verify_and_detect_drift(self):
        self.cli()
        self.cli("--check", expected=1)
        self.assertFalse(self.home.exists())
        self.cli("--apply")
        rules = self.home / ".agents/AGENTS.md"
        self.assertFalse(rules.is_symlink())
        self.assertEqual(rules.read_bytes(), (ROOT / "AGENTS.md").read_bytes())
        for name in (".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/AGENTS.md",
                     ".gemini/GEMINI.md", ".config/opencode/AGENTS.md"):
            self.assertTrue((self.home / name).is_symlink())
            self.assertTrue((self.home / name).samefile(rules))
        for skill in ("checkpoint", "bugfix", "cross-review"):
            source = self.home / ".agents/skills" / skill / "SKILL.md"
            for client in (".claude", ".codex"):
                self.assertTrue((self.home / client / "skills" / skill / "SKILL.md").samefile(source))
        tool = self.home / ".harness/cross_review.py"
        self.assertEqual(tool.read_bytes(), SCRIPT.with_name(tool.name).read_bytes())
        self.cli("--check")
        self.cli("--apply")
        self.assertFalse(list(self.home.rglob("*.bak-*")))
        rules.write_text("custom rules")
        self.cli("--check", expected=1)
        self.cli("--apply", expected=1)
        self.assertEqual((self.home / ".gemini/GEMINI.md").read_text(), "custom rules")

    def test_backup_collisions_preserve_custom_config_and_skills(self):
        old = self.home / ".claude/skills/bugfix/SKILL.md"
        old.parent.mkdir(parents=True)
        old.write_text("custom skill")
        settings = self.home / ".claude/settings.json"
        settings.write_text('{"hooks":{}}')
        rules = self.home / ".claude/CLAUDE.md"
        rules.write_text("one")
        self.cli("--apply", expected=1)
        self.assertFalse((self.home / ".agents").exists())
        self.cli("--apply", "--replace")
        rules.unlink()
        rules.write_text("two")
        self.cli("--apply", "--replace")
        self.cli("--check")
        self.assertEqual(sorted(p.read_text() for p in rules.parent.glob("CLAUDE.md.bak-*")), ["one", "two"])
        self.assertEqual(next(rules.parent.glob("skills.bak-*/bugfix/SKILL.md")).read_text(), "custom skill")
        self.assertEqual(settings.read_text(), '{"hooks":{}}')
        for path in (".codex/config.toml", ".agents/hooks.json", ".gemini/config/hooks.json"):
            self.assertFalse((self.home / path).exists())

    def test_existing_shared_skill_root(self):
        shared = self.home / ".agents/skills"
        shared.mkdir(parents=True)
        client = self.home / ".codex/skills"
        client.parent.mkdir()
        client.symlink_to(os.path.relpath(shared, client.parent), target_is_directory=True)
        self.cli("--apply")
        self.cli("--check")
        self.assertTrue(client.is_symlink())
        self.assertTrue((client / "bugfix/SKILL.md").is_file())

    def test_redirected_parent_is_never_written(self):
        self.home.mkdir()
        outside = self.home.parent / "outside"
        outside.mkdir()
        (self.home / ".agents").symlink_to(outside, target_is_directory=True)
        self.cli("--apply", "--replace", expected=1)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((self.home / ".claude").exists())

    def test_no_changes_on_missing_link_rights_or_failed_publish(self):
        # Simulate Windows without symlink permission, then a failure after
        # the existing instructions have already been moved to a backup.
        rules = self.home / ".agents/AGENTS.md"
        rules.parent.mkdir(parents=True)
        rules.write_text("local")
        rename = Path.rename

        def fail_one_move(src, dst):
            if dst == self.home / ".gemini/GEMINI.md":
                raise OSError("simulated move failure")
            return rename(src, dst)

        for operation in (patch.object(Path, "symlink_to", side_effect=PermissionError("no links")),
                          patch.object(Path, "rename", fail_one_move)):
            args = [str(SCRIPT), "--home", str(self.home), "--apply", "--replace"]
            with operation, patch.object(sys, "argv", args), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as error:
                    runpy.run_path(str(SCRIPT), run_name="__main__")
            self.assertEqual(error.exception.code, 1)
            self.assertEqual(rules.read_text(), "local")
            self.assertEqual([p for p in self.home.rglob("*") if p.is_symlink() or p.is_file()], [rules])


if __name__ == "__main__":
    unittest.main()
