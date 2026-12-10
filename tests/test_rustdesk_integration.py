import os
import tempfile
import shutil
import unittest
from unittest import mock
import main

class TestRustDeskIntegration(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_configured_exe_name_format(self):
        self.assertIn("host=2.24.66.112", main.RUSTDESK_CONFIGURED_EXE_NAME)
        self.assertIn("key=ZLRFJncjCLNFnWE5sL3BJ0uLK0HvV4edO2UqsA29+sc=", main.RUSTDESK_CONFIGURED_EXE_NAME)
        self.assertTrue(main.RUSTDESK_CONFIGURED_EXE_NAME.endswith(".exe"))

    @mock.patch("platform.system", return_value="Linux")
    def test_non_windows_skips_rustdesk(self, mock_system):
        app = mock.MagicMock(spec=main.NeoPOSInstaller)
        result = main.NeoPOSInstaller.find_rustdesk_installed(app)
        self.assertIsNone(result)

        main.NeoPOSInstaller.ensure_rustdesk_installed(app)
        app.find_rustdesk_installed.assert_not_called()

    @mock.patch("platform.system", return_value="Windows")
    def test_find_rustdesk_installed_when_present(self, mock_system):
        fake_exe = os.path.join(self.temp_dir, "RustDesk.exe")
        with open(fake_exe, "w") as f:
            f.write("mock")

        app = mock.MagicMock(spec=main.NeoPOSInstaller)
        with mock.patch("os.path.isfile", side_effect=lambda p: p == fake_exe):
            with mock.patch.dict(os.environ, {"ProgramFiles": self.temp_dir}):
                # Path candidate check
                with mock.patch("os.path.join", return_value=fake_exe):
                    found = main.NeoPOSInstaller.find_rustdesk_installed(app)
                    self.assertEqual(found, fake_exe)

    @mock.patch("platform.system", return_value="Windows")
    def test_offline_rustdesk_installer_discovery(self, mock_system):
        fake_installer = os.path.join(self.temp_dir, "rustdesk-1.3.8-x86_64.exe")
        with open(fake_installer, "wb") as f:
            f.write(b"0" * 6_000_000)

        app = mock.MagicMock(spec=main.NeoPOSInstaller)
        with mock.patch("os.path.isdir", return_value=True):
            with mock.patch("os.listdir", return_value=["rustdesk-1.3.8-x86_64.exe"]):
                with mock.patch("os.path.isfile", return_value=True):
                    with mock.patch("os.path.getsize", return_value=6_000_000):
                        found = main.NeoPOSInstaller.find_offline_rustdesk_installer(app)
                        self.assertIsNotNone(found)
                        self.assertTrue(found.lower().endswith(".exe"))

    @mock.patch("platform.system", return_value="Windows")
    def test_ensure_rustdesk_installed_already_present(self, mock_system):
        app = mock.MagicMock(spec=main.NeoPOSInstaller)
        app.find_rustdesk_installed.return_value = r"C:\Program Files\RustDesk\RustDesk.exe"
        app.configure_rustdesk_unattended = mock.MagicMock()
        
        main.NeoPOSInstaller.ensure_rustdesk_installed(app)
        # Should not attempt download or subprocess when already present
        app.find_offline_rustdesk_installer.assert_not_called()
        app.configure_rustdesk_unattended.assert_called_once_with(
            r"C:\Program Files\RustDesk\RustDesk.exe", mock.ANY
        )

    @mock.patch("platform.system", return_value="Windows")
    @mock.patch("subprocess.run")
    def test_ensure_rustdesk_installs_silently_with_offline_installer(self, mock_subproc, mock_system):
        mock_subproc.return_value = mock.MagicMock(returncode=0, stdout="", stderr="")
        app = mock.MagicMock(spec=main.NeoPOSInstaller)
        app.find_rustdesk_installed.side_effect = [None, r"C:\Program Files\RustDesk\RustDesk.exe"]
        app.configure_rustdesk_unattended = mock.MagicMock()

        fake_offline = os.path.join(self.temp_dir, "rustdesk.exe")
        with open(fake_offline, "w") as f:
            f.write("mock installer")

        app.find_offline_rustdesk_installer.return_value = fake_offline

        with mock.patch("shutil.copyfile") as mock_copy:
            with mock.patch("os.path.isfile", return_value=True):
                main.NeoPOSInstaller.ensure_rustdesk_installed(app)
                mock_copy.assert_called_once()
                mock_subproc.assert_called_once()
                args, kwargs = mock_subproc.call_args
                self.assertIn("--silent-install", args[0])
                app.configure_rustdesk_unattended.assert_called_once_with(
                    r"C:\Program Files\RustDesk\RustDesk.exe", mock.ANY
                )

    @mock.patch("subprocess.run")
    def test_configure_rustdesk_unattended_sets_unique_password_and_options(self, mock_subproc):
        mock_subproc.side_effect = [
            mock.MagicMock(returncode=0, stdout="", stderr=""),
            mock.MagicMock(returncode=0, stdout="", stderr=""),
            mock.MagicMock(returncode=0, stdout="", stderr=""),
            mock.MagicMock(returncode=0, stdout="123456789\n", stderr=""),
        ]
        app = mock.MagicMock(spec=main.NeoPOSInstaller)
        app._rustdesk_password = ""
        fake_exe = os.path.join(self.temp_dir, "RustDesk.exe")
        with open(fake_exe, "w") as f:
            f.write("mock")

        main.NeoPOSInstaller.configure_rustdesk_unattended(app, fake_exe, install_dir=self.temp_dir)
        self.assertEqual(mock_subproc.call_count, 4)

        calls = [c[0][0] for c in mock_subproc.call_args_list]
        self.assertEqual(calls[0][:2], [fake_exe, "--password"])
        generated_pw = calls[0][2]
        self.assertGreaterEqual(len(generated_pw), 14)
        self.assertNotIn("neopossoporte2026!", generated_pw.lower())
        self.assertEqual(calls[1], [fake_exe, "--option", "approve-mode", "password"])
        self.assertEqual(calls[2], [fake_exe, "--option", "verification-method", "use-both-passwords"])
        self.assertEqual(calls[3], [fake_exe, "--get-id"])
        self.assertEqual(app._rustdesk_id, "123456789")

    def test_unique_rustdesk_password_per_install_and_not_in_credentials_txt(self):
        pw_one = main.generate_rustdesk_password()
        pw_two = main.generate_rustdesk_password()
        self.assertNotEqual(pw_one, pw_two)
        self.assertGreaterEqual(len(pw_one), 16)

        install_dir = os.path.join(self.temp_dir, "NeoPOS")
        backend_dir = os.path.join(install_dir, "local", "backend")
        os.makedirs(backend_dir, exist_ok=True)
        with open(os.path.join(backend_dir, ".env.example"), "w", encoding="utf-8") as f:
            f.write(
                "APP_ENV=production\n"
                "DATABASE_URL=postgres://pos:CHANGE_ME@postgres:5432/pos\n"
                "JWT_SECRET=GENERATED_ON_FIRST_START\n"
                "LICENSE_SIGNING_SECRET=GENERATED_ON_FIRST_START\n"
                "ADMIN_PASSWORD=GENERATED_ON_FIRST_START\n"
                "CASHIER_PASSWORD=GENERATED_ON_FIRST_START\n"
            )
        with open(os.path.join(install_dir, "release-manifest.json"), "w", encoding="utf-8") as f:
            f.write('{"app_version": "v0.9.0-beta"}')

        app = main.NeoPOSInstaller.__new__(main.NeoPOSInstaller)
        app.credentials_path = None
        app.local_credentials = {}
        app.append_log = lambda *_args, **_kwargs: None
        app._credential_directory = lambda: None
        app.find_rustdesk_installed = lambda: None
        app._rustdesk_password = None
        app._rustdesk_id = "987654321"

        with mock.patch("platform.system", return_value="Linux"):
            app.ensure_runtime_environment(install_dir)

        env_values = app._read_env_file(os.path.join(backend_dir, ".env"))
        first_pw = env_values.get("RUSTDESK_UNATTENDED_PASSWORD", "")
        self.assertGreaterEqual(len(first_pw), 14)
        self.assertEqual(env_values.get("RUSTDESK_ID"), "987654321")

        with open(os.path.join(install_dir, "admin-credentials.txt"), encoding="utf-8") as creds_file:
            creds_text = creds_file.read()
        self.assertNotIn(first_pw, creds_text)
        self.assertNotIn("RUSTDESK", creds_text.upper())

        # Subsequent run / upgrade preserves the existing unique password
        app._rustdesk_password = None
        with mock.patch("platform.system", return_value="Linux"):
            app.ensure_runtime_environment(install_dir)
        env_values_after = app._read_env_file(os.path.join(backend_dir, ".env"))
        self.assertEqual(env_values_after.get("RUSTDESK_UNATTENDED_PASSWORD"), first_pw)

    @mock.patch("platform.system", return_value="Windows")
    def test_ensure_rustdesk_error_does_not_raise(self, mock_system):
        app = mock.MagicMock(spec=main.NeoPOSInstaller)
        app.find_rustdesk_installed.side_effect = Exception("Registry error")
        # Ensure it does NOT throw
        try:
            main.NeoPOSInstaller.ensure_rustdesk_installed(app)
        except Exception as e:
            self.fail(f"ensure_rustdesk_installed raised an exception: {e}")

if __name__ == "__main__":
    unittest.main()
