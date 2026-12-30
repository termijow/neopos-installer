from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SecurityRegressionTests(unittest.TestCase):
    def test_uninstaller_never_runs_global_docker_prune(self):
        source = (ROOT / "uninstaller.py").read_text(encoding="utf-8")
        self.assertNotIn('"system", "prune"', source)

    def test_linux_service_uses_root_owned_runtime(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('LINUX_RUNTIME_DIR = "/opt/neopos-local"', source)
        self.assertIn("WorkingDirectory={LINUX_RUNTIME_DIR}", source)
        self.assertIn('"install", "-o", "root", "-g", "root"', source)
        self.assertIn("privileged=True", source)
        self.assertNotIn("WorkingDirectory={install_dir}", source)

    def test_sudo_password_is_not_passed_as_a_command_argument(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('input=password + "\\n"', source)
        self.assertIn('["sudo", "-S", "-k", "-p", "", "--", "true"]', source)
        self.assertNotIn('command.append(self._sudo_password)', source)

    def test_updates_preserve_data_and_refresh_runtime_version(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"APP_VERSION", installed_version', source)
        self.assertIn('"UPDATE_MANIFEST_URL",', source)
        self.assertIn("PERSISTENT_VOLUME_MOUNTS", source)
        self.assertNotIn('"down", "-v"', source)

    def test_linux_override_compose_is_preserved_and_passed(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("docker-compose.override.yml", source)
        self.assertIn("runtime_override", source)
        self.assertIn("compose_args", source)

    def test_linux_ci_uses_baseline_x86_64_python_without_avx(self):
        workflow = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
        linux_section = workflow.split("build-linux:")[1].split("release:")[0]
        self.assertIn("runs-on: ubuntu-22.04", linux_section)
        self.assertNotIn("actions/setup-python", linux_section)
        self.assertIn("objdump -d", linux_section)
        self.assertIn("update-linux.sh", linux_section)


if __name__ == "__main__":
    unittest.main()
