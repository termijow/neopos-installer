import json
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from tests.test_linux_docker import installer_main, installer_without_ui


class WindowsFirewallAndLanTests(unittest.TestCase):
    @mock.patch.object(installer_main.platform, "system", return_value="Linux")
    def test_firewall_helper_is_noop_on_non_windows(self, _system):
        installer = installer_without_ui()
        with mock.patch.object(installer_main.subprocess, "run") as run:
            result = installer.ensure_windows_firewall_rules()
        self.assertFalse(result)
        run.assert_not_called()

    @mock.patch.object(installer_main.platform, "system", return_value="Windows")
    def test_firewall_helper_creates_private_and_domain_rule_on_windows(self, _system):
        installer = installer_without_ui()
        with mock.patch.object(installer, "find_powershell", return_value="powershell.exe"):
            with mock.patch.object(installer_main.subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, "CREATED\n", "")
                result = installer.ensure_windows_firewall_rules()

        self.assertTrue(result)
        command = run.call_args.args[0]
        ps_body = command[-1]
        self.assertIn("NeoPOS_Local_LAN", ps_body)
        self.assertIn("5173,8080", ps_body)
        self.assertIn("Private,Domain", ps_body)
        self.assertTrue(any("FIREWALL" in line and "5173, 8080" in line for line in installer.logs))

    @mock.patch.object(installer_main.platform, "system", return_value="Windows")
    def test_firewall_helper_warns_with_manual_command_when_not_admin_and_missing(self, _system):
        installer = installer_without_ui()
        with mock.patch.object(installer, "find_powershell", return_value="powershell.exe"):
            with mock.patch.object(installer_main.subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess(
                    [], 0, "PUBLIC_PROFILE\nMISSING_NO_ADMIN\n", ""
                )
                result = installer.ensure_windows_firewall_rules()

        self.assertFalse(result)
        self.assertTrue(any("Pública" in line for line in installer.logs))
        self.assertTrue(any("New-NetFirewallRule" in line and "Private,Domain" in line for line in installer.logs))

    def test_read_lan_access_summary_parses_network_info_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            backups_dir = Path(tmp) / "backups"
            backups_dir.mkdir(parents=True, exist_ok=True)
            (backups_dir / "network_info.json").write_text(
                json.dumps({"ip": "192.168.1.45", "mdns": "desktop-njibrup.local"}),
                encoding="utf-8-sig",
            )
            summary = installer_main.NeoPOSInstaller._read_lan_access_summary(tmp)
        self.assertEqual(
            summary,
            {"ip": "192.168.1.45", "mdns": "desktop-njibrup.local"},
        )


if __name__ == "__main__":
    unittest.main()
