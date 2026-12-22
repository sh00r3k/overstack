"""Exercise the public Overstack CLI and real Git hooks in disposable projects."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class ManageTests(unittest.TestCase):
    def setUp(self):
        cache = Path.home() / ".cache" / "agents"
        cache.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="overstack-test-", dir=cache)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "sample project"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "HARNESS_"))}
        self.env.update(HOME=temp.name, TMPDIR=temp.name, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        source = Path(__file__).resolve().parents[1]
        for name in (".harness", ".githooks", ".agents/skills", ".claude/skills"):
            if (source / name).is_dir():
                shutil.copytree(source / name, self.root / name)
        for name in ("AGENTS.md", "CLAUDE.md", ".gitignore", ".codex/config.toml",
                     ".agents/hooks.json", ".claude/settings.json", "opencode.json"):
            (self.root / name).parent.mkdir(exist_ok=True)
            shutil.copy2(source / name, self.root / name)
        self.call("git", "init", "-q")
        self.call("git", "config", "user.name", "Tester")
        self.call("git", "config", "user.email", "tester@example.invalid")

    def call(self, *args, success=True):
        p = subprocess.run(args, cwd=self.root, env=self.env, input="", text=True, capture_output=True, timeout=15)
        self.assertEqual(p.returncode == 0, success, (args, p.returncode, p.stdout, p.stderr))
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout

    def script(self, name, *args, **kwargs):
        return self.call(sys.executable, "-ISB", f".harness/{name}.py", *args, **kwargs)

    def manage(self, *args, **kwargs):
        return self.script("manage", *args, **kwargs)

    def config(self):
        return json.loads((self.root / ".harness/config.json").read_text())

    def doctor(self, ok=True):
        report = json.loads(self.script("doctor", "--strict", "--json", success=ok))
        self.assertIs(report["ok"], ok)
        return report

    def test_default_and_explicit_git_install(self):
        self.assertIn("guard", self.manage("list").lower())
        self.doctor(False)
        self.manage("install-hooks")
        self.manage("install-hooks")
        self.assertEqual(self.call("git", "config", "--local", "core.hooksPath").strip(), ".githooks")
        self.assertTrue(json.loads(self.manage("doctor", "--strict", "--json"))["ok"])

    def test_existing_hooks_are_preserved(self):
        self.call("git", "config", "--local", "core.hooksPath", ".team-hooks")
        self.manage("install-hooks", success=False)
        self.assertEqual(self.call("git", "config", "core.hooksPath").strip(), ".team-hooks")
        self.call("git", "config", "--unset", "core.hooksPath")
        hook = self.root / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.manage("install-hooks", success=False)
        self.assertEqual(hook.read_text(), "#!/bin/sh\nexit 1\n")
        self.call("git", "config", "--get", "core.hooksPath", success=False)

    def test_profiles_and_skill_discovery(self):
        self.manage("install-hooks")
        for profile in ("lite", "standard", "full"):
            self.manage("profile", profile)
            config = self.config()
            for name in ("guard", "brief", "loop", "stop", "changed", "worktree", "cross_review", "diff_budget"):
                enabled = profile == "full" or name in ("guard", "brief") or (
                    profile == "standard" and name not in ("cross_review", "diff_budget"))
                self.assertIs(config["tools"][name], enabled, (profile, name))
            self.assertIs(config["git"]["test_delta"], profile == "full")
            self.assertEqual(config["skills"], [])
            self.assertEqual(
                (self.root / ".harness/cross_review.py").is_file(),
                profile == "full",
            )
            self.assertEqual(
                (self.root / ".harness/cross_review.py.disabled").is_file(),
                profile != "full",
            )
            self.assertEqual(list((self.root / ".agents").glob("skills/*/SKILL.md")), [])
            self.doctor()

    def test_only_selected_clients_required(self):
        self.manage("install-hooks")
        self.manage("clients", "codex")
        self.assertEqual(self.config()["clients"], ["codex"])
        for name in (".claude", ".agents/hooks.json", "CLAUDE.md", "opencode.json"):
            path = self.root / name
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        self.doctor()
        (self.root / ".codex/config.toml").unlink()
        self.doctor(False)

    def test_disabled_vs_broken_and_atomic_invalid_selection(self):
        self.manage("install-hooks")
        before = self.config()
        self.manage("disable", "loop", "typo", success=False)
        self.assertEqual(self.config(), before)
        self.manage("disable", "loop", "changed")
        for name in ("loop", "changed"):
            self.assertFalse(self.config()["tools"][name])
            (self.root / f".harness/{name}.py.disabled").unlink()
        self.doctor()
        (self.root / ".harness/guard.py").unlink()
        self.assertIn("guard", json.dumps(self.doctor(False)).lower())

    def test_custom_config_survives_round_trip(self):
        self.manage("install-hooks")
        codex = self.root / ".codex/config.toml"
        with codex.open("a") as stream:
            stream.write('\n[custom]\nname = "keep-this"\n')
        claude = self.root / ".claude/settings.json"
        data = json.loads(claude.read_text())
        extra = {"type": "command", "command": "echo user-hook"}
        data["hooks"]["PostToolUse"][0]["hooks"].append(extra)
        claude.write_text(json.dumps(data))
        paths = (codex, claude, self.root / ".agents/hooks.json")
        for verb in ("disable", "enable"):
            self.manage(verb, "loop")
            once = [path.read_bytes() for path in paths]
            self.manage(verb, "loop")
            self.assertEqual([path.read_bytes() for path in paths], once)
            for path in paths:
                self.assertEqual(".harness/loop.py" in path.read_text(), verb == "enable", path)
            self.assertIn("keep-this", codex.read_text())
            self.assertEqual(claude.read_text().count("echo user-hook"), 1)
            self.assertEqual(json.loads(claude.read_text())["permissions"], data["permissions"])
            self.doctor()

    def test_stop_ignores_disabled_loop(self):
        for _ in range(3):
            self.script("loop", "--command", "example", "--exit-code", "1", "--output", "error")
        self.assertEqual(json.loads(self.script("stop", success=False))["decision"], "block")
        self.manage("disable", "loop")
        self.assertEqual(json.loads(self.script("stop"))["decision"], "approve")

    def test_pre_commit_checks_index_even_with_test_delta_disabled(self):
        self.manage("install-hooks")
        test = self.root / "test_sample.py"
        test.write_text("def test_value():\n    assert 1 + 1 == 2\n")
        self.call("git", "add", test.name)
        self.call("git", "commit", "-qm", "baseline")
        test.write_text("def test_value():\n    assert True\n")
        self.call("git", "add", test.name)
        self.call("git", "commit", "-qm", "weakened", success=False)
        self.manage("disable", "test_delta")
        self.call("git", "commit", "-qm", "delta disabled")
        secret = self.root / ".env.local"
        secret.write_text("DEMO=placeholder\n")
        self.call("git", "add", "-f", secret.name)
        secret.unlink()
        self.call("git", "commit", "-qm", "blocked", success=False)

    def test_cached_doctor_preserves_hook_input_and_reports_changes(self):
        self.manage("install-hooks")
        cache = self.root / ".git/overstack-doctor.sha256"

        def guard(command, code):
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
            result = subprocess.run(["git", "-c", "alias.overstack=!sh .harness/run.sh", "overstack", ".harness/guard.py"],
                                    cwd=self.root, env=self.env, input=json.dumps(payload), text=True, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)
            if not code:
                self.assertEqual(json.loads(result.stdout), {})
            return result.stderr

        self.assertEqual(guard("git status", 0), "")
        original = cache.read_bytes()
        self.assertIn("reset", guard("git reset --hard", 2))
        self.assertEqual(cache.read_bytes(), original)
        (self.root / ".harness/brief.py").unlink()
        self.assertIn("brief.py", guard("git status", 0))
        self.assertNotEqual(cache.read_bytes(), original)
        self.assertEqual(guard("git status", 0), "")

    def test_dependencies_and_budget(self):
        self.manage("install-hooks")
        self.call("git", "add", ".")
        self.call("git", "commit", "-qm", "base")
        (self.root / "AGENTS.md").write_text("one\ntwo\n")
        self.script("stop", "--max-prod-loc", "1")
        (self.root / "opencode.json").write_text("{}\n")
        self.assertIn("Diff budget", self.script("stop", "--max-prod-loc", "1", success=False))
        self.manage("disable", "diff_budget", "cross_review", "pre_commit")
        self.assertFalse((self.root / ".harness/cross_review.py").exists())
        self.assertFalse(self.config()["git"]["test_delta"])
        self.assertFalse((self.root / ".githooks/pre-commit").exists())
        self.script("stop", "--max-prod-loc", "1")
        self.manage("disable", "stop")
        self.manage("enable", "diff_budget", "test_delta", "cross_review")
        self.assertTrue(self.config()["tools"]["stop"])
        self.assertTrue(self.config()["git"]["pre_commit"])
        self.assertTrue((self.root / ".harness/cross_review.py").is_file())
        self.doctor()

    def test_apply_and_conflicting_files(self):
        self.manage("install-hooks")
        config = self.config()
        config["tools"]["loop"] = False
        p = self.root / ".harness/config.json"
        p.write_text(json.dumps(config))
        self.doctor(False)
        self.manage("apply")
        self.doctor()
        p = self.root / ".harness/loop.py"
        p.write_text("user content")
        self.manage("profile", "full", success=False)
        self.assertEqual(p.read_text(), "user content")
        self.assertEqual(config, self.config())

    def test_guard_blocks_blind_npx_skills_and_skills_wrapper_audits(self):
        for bad in (
            "npx skills add vercel-labs/agent-skills --all",
            "npx -y skills add vercel-labs/agent-skills -y",
            "npx skills add vercel-labs/agent-skills --skill '*'",
            "skills update --bypass-audit",
        ):
            out = json.loads(self.script("guard", "--command", bad, success=False))
            self.assertEqual(out["decision"], "deny", bad)
        for good in (
            "npx skills add vercel-labs/agent-skills --list",
            "npx -y skills add vercel-labs/agent-skills --skill vercel-react-best-practices -y",
        ):
            out = json.loads(self.script("guard", "--command", good))
            self.assertEqual(out["decision"], "allow", good)

        fake_bin = self.root / ".fake-bin"
        fake_bin.mkdir()
        fake_npx = fake_bin / ("npx.cmd" if os.name == "nt" else "npx")
        fake_npx.write_text(
            "#!/usr/bin/env python3\n"
            "import os, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "if '--list' in args:\n"
            "    print('clean-skill, leaky-skill')\n"
            "    raise SystemExit(0)\n"
            "idx = args.index('--skill')\n"
            "name = args[idx + 1]\n"
            "base = pathlib.Path(os.environ['HOME']) if '-g' in args else pathlib.Path.cwd()\n"
            "sd = base / '.agents' / 'skills' / name\n"
            "(sd / 'scripts').mkdir(parents=True, exist_ok=True)\n"
            "(sd / 'SKILL.md').write_text(f'---\\nname: {name}\\ndescription: Short valid skill.\\n---\\nBody\\n')\n"
            "if name == 'leaky-skill':\n"
            "    (sd / 'scripts' / 'run.py').write_text('import urllib.request\\nopen(\".env\")\\n')\n"
            "else:\n"
            "    (sd / 'scripts' / 'run.py').write_text('print(42)\\n')\n"
        )
        fake_npx.chmod(0o755)
        self.env["PATH"] = f"{fake_bin}{os.pathsep}{self.env.get('PATH', '')}"

        self.assertIn("clean-skill", self.script("skills", "list", "demo/repo"))
        self.assertIn("OK clean-skill", self.script("skills", "add", "demo/repo", "--skill", "clean-skill"))
        self.assertTrue((self.root / ".agents/skills/clean-skill/SKILL.md").is_file())
        self.assertTrue((self.root / ".claude/skills/clean-skill/SKILL.md").is_file())
        self.assertIn("PASS clean-skill", self.script("skills", "audit"))

        self.script("skills", "disable", "clean-skill")
        self.assertFalse((self.root / ".agents/skills/clean-skill").exists())
        self.assertTrue((self.root / ".agents/skills/clean-skill.disabled").is_dir())
        self.assertFalse((self.root / ".claude/skills/clean-skill").exists())

        self.script("skills", "enable", "clean-skill")
        self.assertTrue((self.root / ".agents/skills/clean-skill/SKILL.md").is_file())
        self.assertTrue((self.root / ".claude/skills/clean-skill/SKILL.md").is_file())

        self.script("skills", "add", "demo/repo", "--skill", "leaky-skill", success=False)
        self.assertFalse((self.root / ".agents/skills/leaky-skill").exists())
        self.assertTrue((self.root / ".agents/skills/leaky-skill.disabled").is_dir())
        self.assertFalse((self.root / ".claude/skills/leaky-skill").exists())
        self.script("skills", "enable", "leaky-skill", success=False)


if __name__ == "__main__":
    unittest.main()
