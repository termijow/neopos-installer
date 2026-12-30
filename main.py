import customtkinter as ctk
import tkinter.messagebox as messagebox
import tkinter.simpledialog as simpledialog
import sys
import json
import os
import re
import subprocess
import threading
import time
import platform
import secrets
import shutil
import tempfile
from datetime import datetime
import urllib.error
import urllib.request
import webbrowser
import zipfile


NEOPOS_LOCAL_RELEASE_URL = (
    "https://github.com/termijow/neopos-installer/releases/latest/download/neopos-local.zip"
)
NEOPOS_LOCAL_MANIFEST_URL = (
    "https://github.com/termijow/neopos-installer/releases/latest/download/neopos-local-manifest.json"
)
WINDOWS_AUTOSTART_TASK = "NeoPOS Local Services"
LOCAL_COMPOSE_PROJECT = "neopos-local"
LINUX_RUNTIME_DIR = "/opt/neopos-local"
LINUX_SYSTEMD_UNIT = "/etc/systemd/system/neopos-local.service"
LOCAL_COMPOSE_SERVICES = {"api", "frontend", "postgres", "printer", "minio"}
LOCAL_FRONTEND_URL = "http://127.0.0.1:5173"
DOCKER_READY_TIMEOUT_SECONDS = 180
LINUX_DOCKER_READY_TIMEOUT_SECONDS = 30
LOCAL_SERVICES_READY_TIMEOUT_SECONDS = 180
BUNDLED_RELEASE_FILENAME = "neopos-local.zip"
DEFAULT_CLOUD_URL = "https://api.neopos.com.co"
LEGACY_CLOUD_URL = "https://api-neopos-cloud.prismabitetesting.xyz"
DEFAULT_UPDATE_MANIFEST_URL = NEOPOS_LOCAL_MANIFEST_URL

# RustDesk Remote Support Server Parameters
RUSTDESK_SERVER_HOST = "2.24.66.112"
RUSTDESK_SERVER_KEY = "ZLRFJncjCLNFnWE5sL3BJ0uLK0HvV4edO2UqsA29+sc="
RUSTDESK_WINDOWS_DOWNLOAD_URL = (
    "https://github.com/rustdesk/rustdesk/releases/download/1.3.8/rustdesk-1.3.8-x86_64.exe"
)
RUSTDESK_CONFIGURED_EXE_NAME = (
    f"rustdesk-host={RUSTDESK_SERVER_HOST},key={RUSTDESK_SERVER_KEY}.exe"
)
RUSTDESK_PERMANENT_PASSWORD = os.environ.get("NEOPOS_RUSTDESK_PASSWORD", "").strip()
LEGACY_RUSTDESK_PASSWORDS = {
    "neopossoporte2026!",
    "neosoporte2026!",
    "changeme",
    "generated_on_first_start",
}
_RUSTDESK_PASSWORD_ALPHABET = (
    "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%*"
)


def generate_rustdesk_password(length: int = 16) -> str:
    """Generate a unique per-installation unattended RustDesk password."""
    return "".join(secrets.choice(_RUSTDESK_PASSWORD_ALPHABET) for _ in range(length))
REQUIRED_RELEASE_MEMBERS = {
    "start.ps1",
    "docker-compose.yml",
    "Abrir_NeoPOS.bat",
    "Actualizar_IP.bat",
    "init.sql",
    "local/backend/.env.example",
    "release-images.json",
    "release-manifest.json",
    "images/api.tar",
    "images/printer.tar",
    "images/frontend.tar",
}
PERSISTENT_VOLUME_MOUNTS = (
    "postgres-data:/var/lib/postgresql/data",
    "minio-data:/data",
)
FORBIDDEN_RELEASE_SUFFIXES = (
    ".go",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    "Dockerfile",
    ".env",
)

def create_linux_shortcuts(install_dir, logger=None):
    """Create Desktop and Application menu shortcuts for NeoPOS on Linux."""
    if platform.system() != "Linux":
        return
    log = logger or (lambda msg: None)
    try:
        log("[*] Creando accesos directos de Linux en Escritorio y Menú de Aplicaciones...")
        launcher = os.path.join(install_dir, "Abrir_NeoPOS.sh")
        if not os.path.exists(launcher):
            launcher = os.path.join(install_dir, "start.sh")

        if os.path.exists(launcher):
            try:
                os.chmod(launcher, 0o755)
            except OSError:
                pass

        desktop_content = (
            "[Desktop Entry]\n"
            "Version=1.0\n"
            "Type=Application\n"
            "Name=NeoPOS\n"
            "Comment=Sistema Punto de Venta NeoPOS Local\n"
            f"Exec=\"{launcher}\"\n"
            f"Path={install_dir}\n"
            "Icon=utilities-terminal\n"
            "Terminal=false\n"
            "Categories=Office;Finance;\n"
        )

        home = os.path.expanduser("~")

        # 1. ~/.local/share/applications/neopos.desktop
        apps_dir = os.path.join(home, ".local", "share", "applications")
        os.makedirs(apps_dir, exist_ok=True)
        apps_file = os.path.join(apps_dir, "neopos.desktop")
        with open(apps_file, "w", encoding="utf-8") as f:
            f.write(desktop_content)
        try:
            os.chmod(apps_file, 0o755)
        except OSError:
            pass

        # 2. ~/Desktop/NeoPOS.desktop (and ~/Escritorio if present)
        desktop_dirs = [os.path.join(home, "Desktop")]
        escritorio = os.path.join(home, "Escritorio")
        if os.path.isdir(escritorio):
            desktop_dirs.append(escritorio)

        for d in desktop_dirs:
            os.makedirs(d, exist_ok=True)
            desktop_file = os.path.join(d, "NeoPOS.desktop")
            with open(desktop_file, "w", encoding="utf-8") as f:
                f.write(desktop_content)
            try:
                os.chmod(desktop_file, 0o755)
            except OSError:
                pass

        log("[+] Accesos directos de Linux creados correctamente.")
    except Exception as ex:
        log(f"[WARN] No se pudieron crear los accesos directos de Linux: {ex}")


class NeoPOSInstaller(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.install_dir = None
        self.confirmed_breaking_version = None
        self.log_path = os.path.join(tempfile.gettempdir(), "neopos-installer.log")
        self.install_log_path = os.path.join(
            os.path.expanduser("~"), "NeoPOS", "installer.log"
        )
        self.logs_visible = True
        self.task_running = False
        self.credentials_path = None
        self.local_credentials = {}
        self._sudo_password = None
        self._docker_requires_sudo = False

        self.title("NeoPOS Installer")
        self.geometry("820x500")
        self.resizable(False, False)

        # Layout
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Main Frame
        self.main_frame = ctk.CTkFrame(self)
        self.main_frame.grid(row=0, column=0, padx=20, pady=20, sticky="nsew")
        self.main_frame.grid_columnconfigure(0, weight=1)

        # Welcome Title
        self.title_label = ctk.CTkLabel(self.main_frame, text="Welcome to NeoPOS", font=ctk.CTkFont(size=24, weight="bold"))
        self.title_label.grid(row=0, column=0, padx=20, pady=(30, 10))

        # Subtitle
        self.subtitle_label = ctk.CTkLabel(self.main_frame, text="Choose your installation type below:", font=ctk.CTkFont(size=14))
        self.subtitle_label.grid(row=1, column=0, padx=20, pady=(0, 30))

        # Options Frame
        self.options_frame = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.options_frame.grid(row=2, column=0, padx=20, pady=10, sticky="ew")
        self.options_frame.grid_columnconfigure(0, weight=1)
        self.options_frame.grid_columnconfigure(1, weight=1)
        self.options_frame.grid_columnconfigure(2, weight=1)

        # Full installation/update button
        self.app_btn = ctk.CTkButton(
            self.options_frame, 
            text="Instalar / Actualizar NeoPOS",
            font=ctk.CTkFont(size=16, weight="bold"),
            height=80,
            command=self.install_app
        )
        self.app_btn.grid(row=0, column=0, padx=10, pady=10, sticky="ew")

        # Full installation/update with web shortcut flow
        self.web_btn = ctk.CTkButton(
            self.options_frame, 
            text="Instalar y abrir Web",
            font=ctk.CTkFont(size=16, weight="bold"),
            height=80,
            fg_color="#2b7a54",
            hover_color="#1e573b",
            command=self.install_web
        )
        self.web_btn.grid(row=0, column=1, padx=10, pady=10, sticky="ew")

        # Start/repair an existing local installation without downloading it again.
        self.repair_btn = ctk.CTkButton(
            self.options_frame,
            text="Iniciar / Reparar servicios",
            font=ctk.CTkFont(size=16, weight="bold"),
            height=80,
            fg_color="#8a5a00",
            hover_color="#6b4600",
            command=self.start_services,
        )
        self.repair_btn.grid(row=0, column=2, padx=10, pady=10, sticky="ew")

        # Descriptions
        self.app_desc = ctk.CTkLabel(
            self.options_frame, 
            text="Instala Docker, NeoPOS Local y\nconfigura el inicio automático.",
            text_color="gray",
            font=ctk.CTkFont(size=12)
        )
        self.app_desc.grid(row=1, column=0, padx=10, pady=0)

        self.web_desc = ctk.CTkLabel(
            self.options_frame, 
            text="Instala los servicios y abre\nel POS en el navegador.",
            text_color="gray",
            font=ctk.CTkFont(size=12)
        )
        self.web_desc.grid(row=1, column=1, padx=10, pady=0)

        self.repair_desc = ctk.CTkLabel(
            self.options_frame,
            text="Usa una instalación existente y levanta\nlos contenedores sin descargarla otra vez.",
            text_color="gray",
            font=ctk.CTkFont(size=12),
        )
        self.repair_desc.grid(row=1, column=2, padx=10, pady=0)

        # Detect previous installation and adapt UI to avoid confusion
        self.is_installed, self.installed_version, detected_dir = self.detect_existing_installation()
        if detected_dir:
            self.install_dir = detected_dir

        if self.is_installed:
            self.title("NeoPOS - Actualización y Mantenimiento")
            self.title_label.configure(text="NeoPOS ya está instalado")
            self.subtitle_label.configure(
                text=f"Se detectó una versión instalada ({self.installed_version}).\nElige la acción que deseas realizar:"
            )

            # Option 1: Actualizar NeoPOS (Primary, keeps all databases and sales)
            self.app_btn.configure(
                text="Actualizar NeoPOS",
                fg_color="#1d4ed8",
                hover_color="#1e40af",
            )
            self.app_desc.configure(
                text="Actualiza el software conservando\ntus ventas, productos y base de datos."
            )

            # Option 2: Desinstalar NeoPOS (Destructive / Red)
            self.web_btn.configure(
                text="Desinstalar NeoPOS",
                command=self.uninstall_app,
                fg_color="#b91c1c",
                hover_color="#991b1b",
            )
            self.web_desc.configure(
                text="Elimina los servicios y accesos de\nNeoPOS de este equipo de forma segura."
            )

            # Option 3: Reparar / Iniciar Servicios
            self.repair_btn.configure(
                text="Reparar / Iniciar",
                command=self.start_services,
                fg_color="#8a5a00",
                hover_color="#6b4600",
            )
            self.repair_desc.configure(
                text="Levanta o repara los servicios locales\nsin volver a descargarlos."
            )

        # Progress Frame (Hidden initially)
        self.progress_frame = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.progress_frame.grid_columnconfigure(0, weight=1)
        self.progress_frame.grid_rowconfigure(3, weight=1)

        self.progress_label = ctk.CTkLabel(self.progress_frame, text="Preparando...", font=ctk.CTkFont(size=14))
        self.progress_label.grid(row=0, column=0, pady=(10, 10))

        self.progressbar = ctk.CTkProgressBar(self.progress_frame, mode="indeterminate")
        self.progressbar.grid(row=1, column=0, sticky="ew", padx=40, pady=(0, 10))

        self.progress_actions = ctk.CTkFrame(self.progress_frame, fg_color="transparent")
        self.progress_actions.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 6))
        self.progress_actions.grid_columnconfigure(0, weight=1)
        self.progress_actions.grid_columnconfigure(1, weight=1)
        self.progress_actions.grid_columnconfigure(2, weight=1)
        self.progress_actions.grid_columnconfigure(3, weight=1)

        self.log_toggle_btn = ctk.CTkButton(
            self.progress_actions,
            text="Ocultar logs",
            command=self.toggle_logs,
        )
        self.log_toggle_btn.grid(row=0, column=0, padx=4, sticky="ew")

        self.open_log_btn = ctk.CTkButton(
            self.progress_actions,
            text="Abrir carpeta de logs",
            command=self.open_log_location,
        )
        self.open_log_btn.grid(row=0, column=1, padx=4, sticky="ew")

        self.open_credentials_btn = ctk.CTkButton(
            self.progress_actions,
            text="Abrir credenciales",
            command=self.open_credentials_file,
            state="disabled",
        )
        self.open_credentials_btn.grid(row=0, column=2, padx=4, sticky="ew")

        self.close_btn = ctk.CTkButton(
            self.progress_actions,
            text="Cerrar",
            command=self.destroy,
            state="disabled",
        )
        self.close_btn.grid(row=0, column=3, padx=4, sticky="ew")

        self.log_box = ctk.CTkTextbox(self.progress_frame, height=150, font=ctk.CTkFont(size=12, family="Consolas"))
        self.log_box.grid(row=3, column=0, sticky="nsew", padx=20, pady=(0, 4))
        self.log_box.insert("0.0", "Iniciando proceso de instalación...\n")
        self.log_box.configure(state="disabled")

        self.log_path_label = ctk.CTkLabel(
            self.progress_frame,
            text=f"Log principal: {self.install_log_path}\nCopia temporal: {self.log_path}",
            text_color="gray",
            font=ctk.CTkFont(size=10),
            wraplength=760,
        )
        self.log_path_label.grid(row=4, column=0, padx=20, pady=(0, 6), sticky="w")

    def detect_existing_installation(self):
        """Detect if NeoPOS is already installed on this machine."""
        candidate_dirs = [
            os.path.join(os.path.expanduser("~"), "NeoPOS"),
            os.path.join(os.environ.get("ProgramFiles", ""), "NeoPOS") if platform.system() == "Windows" else "/opt/neopos",
            "/opt/neopos-local",
        ]
        for cdir in candidate_dirs:
            if not cdir or not os.path.exists(cdir):
                continue
            compose = os.path.join(cdir, "docker-compose.yml")
            manifest_candidates = [
                os.path.join(cdir, "release-manifest.json"),
                os.path.join(cdir, "neopos-local-manifest.json"),
            ]
            env_file = os.path.join(cdir, ".env")
            found_manifest = next((m for m in manifest_candidates if os.path.exists(m)), None)
            if os.path.exists(compose) or found_manifest or os.path.exists(env_file):
                version = "existente"
                if found_manifest:
                    try:
                        with open(found_manifest, "r", encoding="utf-8") as mf:
                            m = json.load(mf)
                            version = m.get("app_version") or m.get("version") or version
                    except Exception:
                        pass
                return True, version, cdir
        return False, None, candidate_dirs[0]

    def uninstall_app(self):
        """Prompt confirmation and run uninstaller."""
        confirm = messagebox.askyesno(
            "Desinstalar NeoPOS",
            "¿Estás seguro de que deseas desinstalar NeoPOS de este equipo?\n\n"
            "Se detendrán los contenedores y servicios.\n"
            "Las copias de seguridad de la base de datos se conservarán.",
            icon="warning"
        )
        if not confirm:
            return

        uninstaller_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uninstaller.py")
        if os.path.exists(uninstaller_path):
            try:
                subprocess.Popen([sys.executable, uninstaller_path])
                self.destroy()
                return
            except Exception as e:
                self.append_log(f"[!] Error al invocar desinstalador: {e}")

        self.show_progress()
        self.progress_label.configure(text="Desinstalando NeoPOS...")
        threading.Thread(target=self.run_uninstall_fallback_task, daemon=True).start()

    def run_uninstall_fallback_task(self):
        try:
            self.after(0, lambda: self.append_log("[*] Deteniendo contenedores de NeoPOS..."))
            target_dir = self.install_dir or os.path.join(os.path.expanduser("~"), "NeoPOS")
            if os.path.exists(target_dir):
                subprocess.run(["docker", "compose", "down"], cwd=target_dir, capture_output=True)
            self.after(0, lambda: self.append_log("[*] NeoPOS desinstalado con éxito."))
            self.after(0, lambda: messagebox.showinfo("Desinstalación", "NeoPOS ha sido detenido y desinstalado."))
            self.after(500, self.destroy)
        except Exception as e:
            self.after(0, lambda: self.append_log(f"[!] Error durante desinstalación: {e}"))

    def append_log(self, text):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        for path in {self.log_path, self.install_log_path}:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "a", encoding="utf-8") as log_file:
                    log_file.write(text + "\n")
            except OSError:
                pass
        print(text)

    def show_progress(self):
        self.task_running = True
        for button in (self.app_btn, self.web_btn, self.repair_btn):
            button.configure(state="disabled")
        self.close_btn.configure(state="disabled")
        self.log_toggle_btn.configure(state="normal")
        self.open_log_btn.configure(state="normal")
        self.open_credentials_btn.configure(state="disabled")
        self.options_frame.grid_forget()
        self.progress_frame.grid(row=2, column=0, padx=20, pady=20, sticky="ew")
        self.progressbar.start()

    def toggle_logs(self):
        self.logs_visible = not self.logs_visible
        if self.logs_visible:
            self.log_box.grid(row=3, column=0, sticky="nsew", padx=20, pady=(0, 4))
            self.log_toggle_btn.configure(text="Ocultar logs")
        else:
            self.log_box.grid_forget()
            self.log_toggle_btn.configure(text="Mostrar logs")

    def open_log_location(self):
        path = self.install_log_path if os.path.exists(self.install_log_path) else self.log_path
        directory = os.path.dirname(path)
        try:
            if platform.system() == "Windows":
                os.startfile(directory)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", directory])
            else:
                subprocess.Popen(["xdg-open", directory])
        except (OSError, AttributeError) as error:
            self.append_log(f"[ERROR] No se pudo abrir la carpeta de logs: {error}")

    def open_credentials_file(self):
        """Open the generated credentials file without writing credentials to logs."""
        path = self.credentials_path
        if not path or not os.path.isfile(path):
            messagebox.showwarning(
                "Credenciales no disponibles",
                "No se encontró el archivo de credenciales iniciales.",
            )
            return
        try:
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except (OSError, AttributeError) as error:
            self.append_log(f"[WARN] No se pudo abrir el archivo de credenciales: {error}")

    def _ask_linux_admin_password_fallback(self):
        """Fallback to zenity, kdialog, or terminal getpass when tkinter fails."""
        has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        prompt_text = (
            "NeoPOS necesita permisos de administrador para iniciar Docker Engine "
            "y registrar sus servicios. Ingresa tu contraseña sudo:"
        )
        if has_display and shutil.which("zenity"):
            try:
                proc = subprocess.run(
                    [
                        "zenity",
                        "--password",
                        "--title=Permisos de administrador - NeoPOS",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode == 0:
                    return proc.stdout.rstrip("\r\n")
                return None
            except Exception:
                pass

        if has_display and shutil.which("kdialog"):
            try:
                proc = subprocess.run(
                    [
                        "kdialog",
                        "--password",
                        prompt_text,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode == 0:
                    return proc.stdout.rstrip("\r\n")
                return None
            except Exception:
                pass

        try:
            import getpass
            return getpass.getpass("NeoPOS - Contraseña sudo: ")
        except Exception:
            return None

    def ask_linux_admin_password(self):
        """Ask for sudo credentials on the UI thread without exposing them in logs."""
        completed = threading.Event()
        answer = {"password": None}
        dialog_failed = [False]

        def prompt():
            try:
                answer["password"] = simpledialog.askstring(
                    "Permisos de administrador",
                    "NeoPOS necesita permisos de administrador para iniciar Docker Engine "
                    "y registrar sus servicios.\n\n"
                    "Ingresa la contraseña sudo de este usuario. Se utilizará únicamente "
                    "durante esta operación y no se guardará en disco ni en los logs.",
                    show="*",
                    parent=self,
                )
            except Exception:
                dialog_failed[0] = True
            finally:
                completed.set()

        try:
            self.after(0, prompt)
            completed.wait()
        except Exception:
            dialog_failed[0] = True

        if dialog_failed[0]:
            return self._ask_linux_admin_password_fallback()

        return answer["password"]

    def ensure_linux_admin_access(self):
        """Validate sudo once before a Linux install or repair operation."""
        if platform.system() != "Linux" or os.geteuid() == 0:
            return
        if self._sudo_password:
            return
        if not shutil.which("sudo"):
            raise RuntimeError(
                "No se encontró sudo. Instálalo o ejecuta el instalador desde una cuenta "
                "con permisos de administrador."
            )

        for attempt in range(1, 4):
            password = self.ask_linux_admin_password()
            if password is None:
                raise RuntimeError(
                    "La autorización de administrador fue cancelada. "
                    "NeoPOS no modificó los servicios del sistema."
                )
            if not password:
                self.after(0, lambda: self.append_log(
                    "[WARN] La contraseña sudo no puede estar vacía."
                ))
                continue

            validation = subprocess.run(
                ["sudo", "-S", "-k", "-p", "", "--", "true"],
                input=password + "\n",
                capture_output=True,
                text=True,
            )
            if validation.returncode == 0:
                self._sudo_password = password
                self.after(0, lambda: self.append_log(
                    "[+] Permisos de administrador verificados."
                ))
                return

            self.after(0, lambda attempt=attempt: self.append_log(
                f"[WARN] No se pudo validar sudo (intento {attempt}/3)."
            ))

        raise RuntimeError(
            "No se pudo validar la contraseña sudo después de 3 intentos. "
            "Confirma que el usuario tenga permisos de administrador."
        )

    def clear_linux_admin_access(self):
        self._sudo_password = None
        self._docker_requires_sudo = False

    def run_process(self, command, privileged=False, **kwargs):
        """Run a command, feeding sudo through stdin only when Linux needs it."""
        password_input = None
        if privileged and platform.system() == "Linux" and os.geteuid() != 0:
            if not self._sudo_password:
                raise RuntimeError("NeoPOS necesita autorización sudo para continuar.")
            command = ["sudo", "-S", "-k", "-p", "", "--", *command]
            uses_text = bool(kwargs.get("text") or kwargs.get("encoding"))
            password_input = (
                self._sudo_password + "\n"
                if uses_text
                else (self._sudo_password + "\n").encode("utf-8")
            )
        return subprocess.run(command, input=password_input, **kwargs)

    def run_docker_process(self, docker_cli, arguments, **kwargs):
        return self.run_process(
            [docker_cli, *arguments],
            privileged=self._docker_requires_sudo,
            **kwargs,
        )

    def run_streaming_process(self, command, cwd=None, env=None, privileged=False):
        """Run a process while forwarding stdout/stderr to the visible log."""
        sudo_password = None
        if privileged and platform.system() == "Linux" and os.geteuid() != 0:
            if not self._sudo_password:
                raise RuntimeError("NeoPOS necesita autorización sudo para continuar.")
            command = ["sudo", "-S", "-k", "-p", "", "--", *command]
            sudo_password = self._sudo_password + "\n"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE if sudo_password is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        if sudo_password is not None and process.stdin is not None:
            process.stdin.write(sudo_password)
            process.stdin.close()
        if process.stdout is not None:
            for line in process.stdout:
                line = line.rstrip()
                if line:
                    self.after(0, lambda value=line: self.append_log(value))
        return process.wait()

    @staticmethod
    def find_bundled_release():
        """Find the production ZIP embedded by PyInstaller or next to main.py."""
        locations = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            locations.append(meipass)
        locations.append(os.path.dirname(os.path.abspath(__file__)))
        locations.append(os.path.dirname(os.path.abspath(sys.executable)))

        seen = set()
        for location in locations:
            if not location or location in seen:
                continue
            seen.add(location)
            candidate = os.path.join(location, BUNDLED_RELEASE_FILENAME)
            if os.path.isfile(candidate):
                return candidate
        return None

    @classmethod
    def validate_release_zip(cls, zip_ref, source_label="el paquete"):
        """Validate the source-free production package before it is extracted."""
        members = set()
        for info in zip_ref.infolist():
            name = info.filename.replace("\\", "/")
            if not name or name.endswith("/"):
                continue
            parts = name.split("/")
            if name.startswith("/") or any(part in {"", ".", ".."} for part in parts):
                raise RuntimeError(f"{source_label} contiene una ruta inválida: {info.filename}")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise RuntimeError(f"{source_label} contiene un enlace simbólico no permitido: {name}")
            members.add(name)

        missing = sorted(REQUIRED_RELEASE_MEMBERS - members)
        if missing:
            raise RuntimeError(
                "La build de producción está incompleta. Falta(n): " + ", ".join(missing)
            )

        try:
            compose_text = zip_ref.read("docker-compose.yml").decode("utf-8")
        except (KeyError, UnicodeDecodeError) as error:
            raise RuntimeError(f"No se pudo leer docker-compose.yml: {error}") from error
        missing_mounts = [mount for mount in PERSISTENT_VOLUME_MOUNTS if mount not in compose_text]
        if missing_mounts:
            raise RuntimeError(
                "La build no declara los volúmenes persistentes requeridos: "
                + ", ".join(missing_mounts)
            )

        forbidden = sorted(
            name
            for name in members
            if name.endswith(FORBIDDEN_RELEASE_SUFFIXES)
            or name.startswith((".git/", "local/backend/internal/", "local/frontend/src/"))
        )
        if forbidden:
            raise RuntimeError(
                "La build de producción contiene código fuente o secretos: "
                + ", ".join(forbidden[:12])
            )

        try:
            manifest = json.loads(zip_ref.read("release-images.json").decode("utf-8"))
        except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RuntimeError(f"No se pudo leer release-images.json: {error}") from error

        images = manifest.get("images") if isinstance(manifest, dict) else None
        if not isinstance(images, list) or not images:
            raise RuntimeError("release-images.json no contiene imágenes de producción.")

        try:
            release_manifest = json.loads(zip_ref.read("release-manifest.json").decode("utf-8"))
        except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RuntimeError(f"No se pudo leer release-manifest.json: {error}") from error
        release_version = release_manifest.get("app_version") if isinstance(release_manifest, dict) else None
        if not isinstance(release_version, str) or not release_version.strip():
            raise RuntimeError("release-manifest.json no contiene una versión de producción válida.")

        for image in images:
            if not isinstance(image, dict):
                raise RuntimeError("release-images.json contiene una imagen inválida.")
            image_name = image.get("name")
            archive = str(image.get("archive", "")).replace("\\", "/")
            if not image_name or not archive or archive.startswith("/") or ".." in archive.split("/"):
                raise RuntimeError("release-images.json contiene una ruta de imagen inválida.")
            if archive not in members:
                raise RuntimeError(f"No se encontró la imagen de producción declarada: {archive}")
            if str(image_name).startswith("neopos-local-"):
                image_tag = str(image_name).rsplit(":", 1)[-1]
                if image_tag != release_version:
                    raise RuntimeError(
                        f"La imagen {image_name} no coincide con la versión del paquete {release_version}."
                    )

        corrupt_member = zip_ref.testzip()
        if corrupt_member is not None:
            raise RuntimeError(f"El ZIP de producción está corrupto: {corrupt_member}")

    @classmethod
    def validate_release_file(cls, archive_path):
        try:
            with zipfile.ZipFile(archive_path, "r") as zip_ref:
                cls.validate_release_zip(zip_ref, os.path.basename(archive_path))
        except zipfile.BadZipFile as error:
            raise RuntimeError(f"El archivo de producción no es un ZIP válido: {error}") from error

    @classmethod
    def validate_extracted_release(cls, install_dir):
        missing = sorted(
            member
            for member in REQUIRED_RELEASE_MEMBERS
            if not os.path.isfile(os.path.join(install_dir, *member.split("/")))
        )
        if missing:
            raise RuntimeError(
                "La instalación quedó incompleta; falta(n): " + ", ".join(missing)
            )

    @staticmethod
    def _read_env_file(env_path):
        values = {}
        if not os.path.exists(env_path):
            return values
        with open(env_path, "r", encoding="utf-8-sig") as env_file:
            for line in env_file:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                values[key.strip()] = value
        return values

    @staticmethod
    def _write_env_value(env_path, key, value):
        lines = []
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8-sig") as env_file:
                lines = env_file.read().splitlines()
        prefix = f"{key}="
        for index, line in enumerate(lines):
            if line.startswith(prefix):
                lines[index] = f"{key}={value}"
                break
        else:
            lines.append(f"{key}={value}")
        with open(env_path, "w", encoding="utf-8", newline="\n") as env_file:
            env_file.write("\n".join(lines) + "\n")
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _credential_directory():
        """Choose one user-visible location for the local credentials file."""
        home = os.path.expanduser("~")
        xdg_download = os.environ.get("XDG_DOWNLOAD_DIR", "").strip()
        if xdg_download:
            xdg_download = xdg_download.replace("$HOME", home)
        candidates = [
            xdg_download,
            os.path.join(home, "Downloads"),
            os.path.join(home, "Descargas"),
            os.path.join(home, "Desktop"),
            os.path.join(home, "Escritorio"),
        ]
        for directory in candidates:
            if directory and os.path.isdir(directory):
                return directory
        default_directory = (
            os.path.join(home, "Descargas")
            if platform.system() == "Linux"
            else os.path.join(home, "Downloads")
        )
        try:
            os.makedirs(default_directory, exist_ok=True)
            return default_directory
        except OSError:
            try:
                fallback_directory = os.path.join(home, "Downloads")
                os.makedirs(fallback_directory, exist_ok=True)
                return fallback_directory
            except OSError:
                return None

    def _write_credentials_files(self, install_dir, values):
        """Write actual local credentials to NeoPOS and Downloads/Desktop.

        The Cloud password is deliberately absent: it is used only to create
        the synchronized local administrator during activation and must never
        be written to disk by the installer.
        """
        content = (
            "NeoPOS Local - credenciales iniciales\n"
            f"Administrador local inicial: {values.get('ADMIN_EMAIL', '')}\n"
            f"Contraseña: {values.get('ADMIN_PASSWORD', '')}\n\n"
            f"Cajero local: {values.get('CASHIER_EMAIL', '')}\n"
            f"Contraseña: {values.get('CASHIER_PASSWORD', '')}\n\n"
            "Al activar la licencia, la cuenta de NeoPOS Cloud usada en la activación\n"
            "también queda creada como administrador local con la misma contraseña.\n"
            "La contraseña de Cloud no se guarda en este archivo.\n"
            "Guarda este archivo en un lugar seguro y elimínalo cuando cambies las contraseñas.\n"
        )
        targets = [os.path.join(install_dir, "admin-credentials.txt")]
        visible_directory = self._credential_directory()
        if visible_directory:
            targets.append(os.path.join(visible_directory, "admin-credentials.txt"))

        for index, credentials_path in enumerate(targets):
            try:
                os.makedirs(os.path.dirname(credentials_path), exist_ok=True)
                with open(credentials_path, "w", encoding="utf-8", newline="\n") as credentials:
                    credentials.write(content)
                try:
                    os.chmod(credentials_path, 0o600)
                except OSError:
                    pass
                if platform.system() == "Windows":
                    try:
                        username = os.environ.get("USERNAME", "").strip()
                        if username:
                            subprocess.run(
                                ["icacls", credentials_path, "/inheritance:r", "/grant:r", f"{username}:(R,W)"],
                                capture_output=True,
                                timeout=10,
                            )
                    except Exception:
                        pass
                if index > 0 or self.credentials_path is None:
                    self.credentials_path = credentials_path
                self.append_log(f"[+] Archivo de credenciales creado en: {credentials_path}")
            except OSError as error:
                self.append_log(f"[WARN] No se pudo guardar el archivo de credenciales: {error}")
        self.local_credentials = {
            "ADMIN_EMAIL": values.get("ADMIN_EMAIL", ""),
            "ADMIN_PASSWORD": values.get("ADMIN_PASSWORD", ""),
            "CASHIER_EMAIL": values.get("CASHIER_EMAIL", ""),
            "CASHIER_PASSWORD": values.get("CASHIER_PASSWORD", ""),
        }

    def ensure_runtime_environment(self, install_dir):
        """Create local secrets without putting credentials in the release ZIP."""
        backend_dir = os.path.join(install_dir, "local", "backend")
        backend_env = os.path.join(backend_dir, ".env")
        root_env = os.path.join(install_dir, ".env")
        os.makedirs(backend_dir, exist_ok=True)
        legacy_install = os.path.exists(backend_env)

        root_values = self._read_env_file(root_env)
        postgres_password = root_values.get("POSTGRES_PASSWORD", "")
        minio_user = root_values.get("MINIO_ROOT_USER", "")
        minio_password = root_values.get("MINIO_ROOT_PASSWORD", "")
        if not postgres_password:
            postgres_password = "pos" if legacy_install else secrets.token_hex(32)
            self._write_env_value(root_env, "POSTGRES_PASSWORD", postgres_password)
        if not minio_user:
            minio_user = "admin" if legacy_install else "neopos-minio"
            self._write_env_value(root_env, "MINIO_ROOT_USER", minio_user)
        if not minio_password:
            minio_password = "password123" if legacy_install else secrets.token_hex(32)
            self._write_env_value(root_env, "MINIO_ROOT_PASSWORD", minio_password)

        backend_is_new = not os.path.exists(backend_env)
        if backend_is_new:
            example_path = os.path.join(backend_dir, ".env.example")
            if not os.path.isfile(example_path):
                raise RuntimeError(
                    "Falta la carpeta o configuración de producción: " + example_path
                )
            shutil.copy2(example_path, backend_env)
            admin_password = secrets.token_hex(24)
            self._write_env_value(backend_env, "APP_ENV", "production")
            self._write_env_value(
                backend_env,
                "DATABASE_URL",
                f"postgres://pos:{postgres_password}@postgres:5432/pos?sslmode=disable",
            )
            self._write_env_value(backend_env, "JWT_SECRET", secrets.token_hex(32))
            self._write_env_value(backend_env, "LICENSE_SIGNING_SECRET", secrets.token_hex(32))
            credential_suffix = secrets.token_hex(4)
            self._write_env_value(backend_env, "ADMIN_EMAIL", f"admin-{credential_suffix}@local.neopos")
            self._write_env_value(backend_env, "CASHIER_EMAIL", f"cajero-{credential_suffix}@local.neopos")
            self._write_env_value(backend_env, "ADMIN_PASSWORD", admin_password)
            cashier_password = secrets.token_hex(24)
            self._write_env_value(backend_env, "CASHIER_PASSWORD", cashier_password)
            self._write_env_value(backend_env, "MINIO_ROOT_USER", minio_user)
            self._write_env_value(backend_env, "MINIO_ROOT_PASSWORD", minio_password)

        else:
            backend_values = self._read_env_file(backend_env)
            self._write_env_value(
                backend_env,
                "MINIO_ROOT_USER",
                backend_values.get("MINIO_ROOT_USER") or minio_user,
            )
            self._write_env_value(
                backend_env,
                "MINIO_ROOT_PASSWORD",
                backend_values.get("MINIO_ROOT_PASSWORD") or minio_password,
            )

        # Repair legacy installations created by older installers. Existing
        # non-placeholder passwords are preserved so a package update cannot
        # invalidate the current administrator or cashier account.
        backend_values = self._read_env_file(backend_env)
        installed_manifest = self.read_installed_manifest(install_dir) or {}
        installed_version = str(installed_manifest.get("app_version", "")).strip().lstrip("v")
        if installed_version:
            self._write_env_value(backend_env, "APP_VERSION", installed_version)
            backend_values["APP_VERSION"] = installed_version
            self.append_log(f"[+] Versión activa de NeoPOS configurada: {installed_version}")
        # The legacy tunnel remains accepted by Cloud during the migration,
        # but installations must converge on the canonical endpoint. This is
        # safe for existing databases: only the remote URL is replaced.
        if backend_values.get("SYNC_REMOTE_URL", "").strip().rstrip("/") == LEGACY_CLOUD_URL:
            self._write_env_value(backend_env, "SYNC_REMOTE_URL", DEFAULT_CLOUD_URL)
            backend_values["SYNC_REMOTE_URL"] = DEFAULT_CLOUD_URL
            self.append_log("[+] URL de NeoPOS Cloud migrada al dominio oficial.")
        if not backend_values.get("UPDATE_MANIFEST_URL", "").strip():
            self._write_env_value(
                backend_env,
                "UPDATE_MANIFEST_URL",
                DEFAULT_UPDATE_MANIFEST_URL,
            )
            backend_values["UPDATE_MANIFEST_URL"] = DEFAULT_UPDATE_MANIFEST_URL
            self.append_log("[+] Canal de actualizaciones estables configurado.")
        for key, size in (("ADMIN_PASSWORD", 24), ("CASHIER_PASSWORD", 24)):
            current = backend_values.get(key, "").strip()
            if not current or current.startswith("GENERATED_"):
                current = secrets.token_hex(size)
                self._write_env_value(backend_env, key, current)
                backend_values[key] = current
        for key, fallback in (("ADMIN_EMAIL", "admin@pos.local"), ("CASHIER_EMAIL", "cajero@neopos.com")):
            if not backend_values.get(key, "").strip():
                self._write_env_value(backend_env, key, fallback)
                backend_values[key] = fallback

        # Unique per-installation unattended RustDesk credentials synced strictly to SUPER_ADMIN in Cloud
        existing_rd_pw = backend_values.get("RUSTDESK_UNATTENDED_PASSWORD", "").strip()
        if not existing_rd_pw or existing_rd_pw.lower() in LEGACY_RUSTDESK_PASSWORDS:
            rd_password = self.resolve_rustdesk_unattended_password(install_dir)
            self._write_env_value(backend_env, "RUSTDESK_UNATTENDED_PASSWORD", rd_password)
            backend_values["RUSTDESK_UNATTENDED_PASSWORD"] = rd_password
            if platform.system() == "Windows":
                installed_rd = self.find_rustdesk_installed()
                if installed_rd:
                    self.configure_rustdesk_unattended(installed_rd, self.append_log, password=rd_password)
        else:
            self._rustdesk_password = existing_rd_pw

        if not backend_values.get("RUSTDESK_ID", "").strip():
            cached_id = getattr(self, "_rustdesk_id", "")
            detected_id = cached_id if isinstance(cached_id, str) and cached_id.strip() else ""
            if not detected_id and platform.system() == "Windows":
                installed_rd = self.find_rustdesk_installed()
                if installed_rd:
                    detected_id = self.detect_rustdesk_id(installed_rd)
            if detected_id:
                self._write_env_value(backend_env, "RUSTDESK_ID", detected_id)
                backend_values["RUSTDESK_ID"] = detected_id

        self._write_credentials_files(install_dir, backend_values)

    def ensure_release_images(self, docker_cli, install_dir):
        """Load every bundled production image and fail clearly if one is missing."""
        manifest_path = os.path.join(install_dir, "release-images.json")
        if not os.path.exists(manifest_path):
            raise RuntimeError(
                "No se encontró release-images.json en la instalación. "
                "La build de producción no se extrajo completa."
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as manifest_file:
                manifest = json.load(manifest_file)
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"No se pudo leer release-images.json: {error}") from error

        images = manifest.get("images") if isinstance(manifest, dict) else None
        if not isinstance(images, list) or not images:
            raise RuntimeError("release-images.json no contiene imágenes de producción.")

        install_root = os.path.abspath(install_dir)
        for image in images:
            image_name = image.get("name")
            archive = image.get("archive")
            if not image_name or not archive:
                raise RuntimeError("release-images.json contiene una imagen incompleta.")

            inspect = self.run_docker_process(
                docker_cli,
                ["image", "inspect", image_name],
                capture_output=True,
                text=True,
            )
            if inspect.returncode == 0:
                self.after(0, lambda name=image_name: self.append_log(
                    f"[IMAGE] {name} ya está cargada."
                ))
                continue

            archive_path = os.path.abspath(os.path.join(install_dir, archive))
            if os.path.commonpath((install_root, archive_path)) != install_root:
                raise RuntimeError(f"La ruta de imagen no es segura: {archive}")
            if not os.path.exists(archive_path):
                raise RuntimeError(f"No se encontró la imagen de producción: {archive_path}")

            self.after(0, lambda name=image_name: self.append_log(
                f"[IMAGE] Cargando {name}..."
            ))
            load_command = [docker_cli, "load", "--input", archive_path]
            returncode = self.run_streaming_process(
                load_command,
                cwd=install_dir,
                privileged=self._docker_requires_sudo,
            )
            if returncode != 0:
                raise RuntimeError(f"No se pudo cargar la imagen {image_name}.")

    def finish_with_error(self, title, error):
        self.task_running = False
        self.progressbar.stop()
        self.progress_label.configure(text="La operación terminó con errores")
        self.append_log(f"[ERROR] {error}")
        self.close_btn.configure(state="normal")
        self.open_log_btn.configure(state="normal")
        messagebox.showerror(
            title,
            f"{error}\n\nLog principal:\n{self.install_log_path}\n\n"
            f"Copia temporal:\n{self.log_path}",
        )

    def register_windows_autostart(self, install_dir):
        """Make Docker Compose start after login silently, applying Docker hardening and WSL2 memory caps."""
        # 1. Blindaje preventivo de Docker Desktop y optimización de WSL2
        harden_script = os.path.join(install_dir, "scripts", "harden_docker_windows.ps1")
        if os.path.exists(harden_script):
            try:
                self.after(0, lambda: self.append_log("[*] Aplicando blindaje de Docker (desactivando GUI emergente y limitando RAM a 2GB)..."))
                subprocess.run(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", harden_script, "-InstallDir", install_dir, "-Silent"],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                self.after(0, lambda: self.append_log("[+] Docker Desktop blindado y .wslconfig configurado (vmmem limitado a 2GB)."))
            except Exception as e:
                self.after(0, lambda e=e: self.append_log(f"[WARN] No se pudo ejecutar blindaje automático de Docker: {e}"))

        # 2. Configurar arranque silencioso 100% invisible
        silent_vbs = os.path.join(install_dir, "start-silent.vbs")
        start_script = os.path.join(install_dir, "start.ps1")
        username = os.environ.get("USERNAME") or ""

        if os.path.exists(silent_vbs):
            command = f'wscript.exe "{silent_vbs}"'
        else:
            command = (
                f'powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{start_script}" '
                "--local --auto"
            )

        task_args = [
            "schtasks",
            "/Create",
            "/TN",
            WINDOWS_AUTOSTART_TASK,
            "/SC",
            "ONLOGON",
            "/DELAY",
            "0000:20",
            "/RL",
            "HIGHEST",
            "/TR",
            command,
            "/F",
        ]
        if username:
            task_args.extend(["/RU", username, "/IT"])
            
        result = subprocess.run(
            task_args,
            capture_output=True,
            text=True,
        )
        task_configured = (result.returncode == 0)
        if not task_configured:
            details = (result.stderr or result.stdout).strip()
            self.after(0, lambda details=details: self.append_log(
                "[WARN] No se pudo configurar el inicio automático de NeoPOS en el Programador de tareas: "
                f"{details}"
            ))

        # Registrar siempre acceso directo en la carpeta de inicio de Windows (Startup)
        # para garantizar arranque en inicio de sesion y visibilidad en el Administrador de Tareas
        startup_registered = False
        try:
            appdata = os.environ.get("APPDATA", "")
            if appdata:
                startup_dir = os.path.join(
                    appdata,
                    "Microsoft",
                    "Windows",
                    "Start Menu",
                    "Programs",
                    "Startup",
                )
                if os.path.isdir(startup_dir):
                    if os.path.exists(silent_vbs):
                        sc_target = "wscript.exe"
                        sc_args = f'"{silent_vbs}"'
                    else:
                        sc_target = os.path.join(install_dir, "Abrir_NeoPOS.bat")
                        sc_args = ""

                    ps_code = f"""
$WshShell = New-Object -ComObject WScript.Shell
$sc = $WshShell.CreateShortcut('{startup_dir}\\NeoPOS-Autostart.lnk')
$sc.TargetPath = '{sc_target}'
$sc.Arguments = '{sc_args}'
$sc.WorkingDirectory = '{install_dir}'
$sc.WindowStyle = 7
$sc.Save()
"""
                    subprocess.run(
                        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_code],
                        check=False,
                        capture_output=True,
                    )
                    startup_registered = True
                    self.after(0, lambda: self.append_log(
                        "[+] Inicio silencioso registrado en la carpeta de inicio de Windows."
                    ))
        except Exception:
            pass


        if task_configured or startup_registered:
            self.after(0, lambda: self.append_log(
                "[+] Inicio automático configurado: los servicios se levantan al iniciar sesión "
                "y Docker Compose los recupera si se caen."
            ))
            return True
        return False

    def create_windows_shortcuts(self, install_dir):
        """Create Desktop and Start Menu shortcuts for NeoPOS app, start.ps1, and Actualizar_IP.bat."""
        if platform.system() != "Windows":
            return
        try:
            self.after(0, lambda: self.append_log("[*] Creando accesos directos en Escritorio y Menú de Inicio..."))
            bat_path = os.path.join(install_dir, "Abrir_NeoPOS.bat")
            start_ps1_path = os.path.join(install_dir, "start.ps1")
            actualizar_bat_path = os.path.join(install_dir, "Actualizar_IP.bat")
            rustdesk_path = self.find_rustdesk_installed() or ""

            silent_vbs = os.path.join(install_dir, "start-silent.vbs")
            if os.path.exists(silent_vbs):
                target_exec = "wscript.exe"
                target_args = f'"{silent_vbs}"'
            else:
                target_exec = bat_path
                target_args = ""

            ps_code = f"""
$WshShell = New-Object -ComObject WScript.Shell
$desktopPaths = @(
    [System.Environment]::GetFolderPath('Desktop'),
    (Join-Path $env:USERPROFILE "Desktop"),
    (Join-Path $env:USERPROFILE "OneDrive\\Desktop"),
    [System.Environment]::GetFolderPath('CommonDesktopDirectory')
) | Where-Object {{ $_ -and (Test-Path $_) }} | Select-Object -Unique

$programsPaths = @(
    [System.Environment]::GetFolderPath('Programs'),
    [System.Environment]::GetFolderPath('CommonPrograms')
) | Where-Object {{ $_ -and (Test-Path $_) }} | Select-Object -Unique

$bat = '{bat_path}'
$targetExec = '{target_exec}'
$targetArgs = '{target_args}'
$ps1 = '{start_ps1_path}'
$act = '{actualizar_bat_path}'
$rustdesk = '{rustdesk_path}'
$root = '{install_dir}'

foreach ($dp in $desktopPaths) {{
    $sc = $WshShell.CreateShortcut((Join-Path $dp "NeoPOS.lnk"))
    $sc.TargetPath = $targetExec
    $sc.Arguments = $targetArgs
    $sc.WorkingDirectory = $root
    $sc.WindowStyle = 7
    $sc.Save()

    if (Test-Path $ps1) {{
        $sc2 = $WshShell.CreateShortcut((Join-Path $dp "NeoPOS - Iniciar Servicios (start.ps1).lnk"))
        $sc2.TargetPath = "powershell.exe"
        $sc2.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$ps1`" --prod"
        $sc2.WorkingDirectory = $root
        $sc2.WindowStyle = 1
        $sc2.Save()
    }}
    if (Test-Path $act) {{
        $sc3 = $WshShell.CreateShortcut((Join-Path $dp "NeoPOS - Actualizar IP de Red.lnk"))
        $sc3.TargetPath = $act
        $sc3.WorkingDirectory = $root
        $sc3.WindowStyle = 1
        $sc3.Save()
    }}
    if ($rustdesk -and (Test-Path $rustdesk)) {{
        $sc4 = $WshShell.CreateShortcut((Join-Path $dp "NeoPOS - Soporte Remoto.lnk"))
        $sc4.TargetPath = $rustdesk
        $sc4.WorkingDirectory = [System.IO.Path]::GetDirectoryName($rustdesk)
        $sc4.WindowStyle = 1
        $sc4.Save()
    }}
}}

foreach ($pp in $programsPaths) {{
    if (Test-Path $bat) {{
        $sc = $WshShell.CreateShortcut((Join-Path $pp "NeoPOS.lnk"))
        $sc.TargetPath = $bat
        $sc.WorkingDirectory = $root
        $sc.WindowStyle = 7
        $sc.Save()
    }}
    if (Test-Path $ps1) {{
        $sc2 = $WshShell.CreateShortcut((Join-Path $pp "NeoPOS - Iniciar Servicios (start.ps1).lnk"))
        $sc2.TargetPath = "powershell.exe"
        $sc2.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$ps1`" --prod"
        $sc2.WorkingDirectory = $root
        $sc2.WindowStyle = 1
        $sc2.Save()
    }}
    if (Test-Path $act) {{
        $sc3 = $WshShell.CreateShortcut((Join-Path $pp "NeoPOS - Actualizar IP de Red.lnk"))
        $sc3.TargetPath = $act
        $sc3.WorkingDirectory = $root
        $sc3.WindowStyle = 1
        $sc3.Save()
    }}
    if ($rustdesk -and (Test-Path $rustdesk)) {{
        $sc4 = $WshShell.CreateShortcut((Join-Path $pp "NeoPOS - Soporte Remoto.lnk"))
        $sc4.TargetPath = $rustdesk
        $sc4.WorkingDirectory = [System.IO.Path]::GetDirectoryName($rustdesk)
        $sc4.WindowStyle = 1
        $sc4.Save()
    }}
}}
"""
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_code],
                check=False,
                capture_output=True,
            )
            self.after(0, lambda: self.append_log("[+] Accesos directos creados correctamente en Escritorio y Menú de Inicio."))
        except Exception as ex:
            self.after(0, lambda ex=ex: self.append_log(f"[-] No se pudieron crear los accesos directos: {ex}"))

    def create_linux_shortcuts(self, install_dir):
        """Create Desktop and Application menu shortcuts for NeoPOS on Linux."""
        create_linux_shortcuts(install_dir, logger=self.append_log)

    def register_linux_autostart(self, install_dir):
        """Install an immutable root-owned runtime and register systemd.

        The editable per-user installation remains the update source, but the
        privileged service never executes Compose or environment files from it.
        """
        runtime_files = (
            ("docker-compose.yml", "docker-compose.yml", "0644"),
            ("init.sql", "init.sql", "0644"),
            (".env", ".env", "0600"),
            (os.path.join("local", "backend", ".env"), os.path.join("local", "backend", ".env"), "0600"),
        )
        for source_name, _, _ in runtime_files:
            source = os.path.join(install_dir, source_name)
            if not os.path.isfile(source):
                raise RuntimeError(f"Falta un archivo necesario para el runtime Linux: {source}")

        self.run_process(
            ["install", "-d", "-o", "root", "-g", "root", "-m", "0750", LINUX_RUNTIME_DIR],
            privileged=True,
            check=True,
        )
        self.run_process(
            [
                "install", "-d", "-o", "root", "-g", "root", "-m", "0750",
                os.path.join(LINUX_RUNTIME_DIR, "local", "backend"),
            ],
            privileged=True,
            check=True,
        )
        for source_name, destination_name, mode in runtime_files:
            self.run_process(
                [
                    "install", "-o", "root", "-g", "root", "-m", mode,
                    os.path.join(install_dir, source_name),
                    os.path.join(LINUX_RUNTIME_DIR, destination_name),
                ],
                privileged=True,
                check=True,
            )

        compose_file = os.path.join(LINUX_RUNTIME_DIR, "docker-compose.yml")
        source_override = os.path.join(install_dir, "docker-compose.override.yml")
        runtime_override = os.path.join(LINUX_RUNTIME_DIR, "docker-compose.override.yml")
        has_override = False
        if os.path.isfile(source_override):
            self.run_process(
                [
                    "install", "-o", "root", "-g", "root", "-m", "0644",
                    source_override,
                    runtime_override,
                ],
                privileged=True,
                check=True,
            )
            has_override = True
        elif os.path.isfile(runtime_override):
            has_override = True

        compose_args = f"-f {compose_file}"
        if has_override:
            compose_args += f" -f {runtime_override}"

        unit = f"""[Unit]
Description=NeoPOS Local Services
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
WorkingDirectory={LINUX_RUNTIME_DIR}
ExecStart=/usr/bin/docker compose --profile linux-mdns -p {LOCAL_COMPOSE_PROJECT} {compose_args} up -d --remove-orphans
ExecStop=/usr/bin/docker compose --profile linux-mdns -p {LOCAL_COMPOSE_PROJECT} {compose_args} stop
RemainAfterExit=yes
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict

[Install]
WantedBy=multi-user.target
"""
        with tempfile.NamedTemporaryFile("w", suffix=".service", delete=False) as unit_file:
            unit_file.write(unit)
            unit_path = unit_file.name
        try:
            self.run_process(
                ["install", "-o", "root", "-g", "root", "-m", "0644", unit_path, LINUX_SYSTEMD_UNIT],
                privileged=True,
                check=True,
            )
            self.run_process(["systemctl", "daemon-reload"], privileged=True, check=True)
            self.run_process(
                ["systemctl", "enable", "neopos-local.service"],
                privileged=True,
                check=True,
            )
            self.run_process(
                ["systemctl", "restart", "neopos-local.service"],
                privileged=True,
                check=True,
            )
        finally:
            try:
                os.remove(unit_path)
            except OSError:
                pass
        self.after(0, lambda: self.append_log(
            "[+] Servicio systemd configurado con runtime root-owned en /opt/neopos-local."
        ))

        setup_cups_path = os.path.join(install_dir, "scripts", "setup_cups.sh")
        if os.path.isfile(setup_cups_path):
            self.after(0, lambda: self.append_log("[*] Configurando colas de impresion CUPS..."))
            try:
                os.chmod(setup_cups_path, 0o755)
                self.run_process(["bash", setup_cups_path, "--no-test"], privileged=True, check=False)
                self.after(0, lambda: self.append_log("[+] Colas de impresion CUPS configuradas."))
            except Exception as ex:
                self.after(0, lambda ex=ex: self.append_log(f"[WARN] No se pudo configurar CUPS: {ex}"))

        self.create_linux_shortcuts(install_dir)

    def verify_windows_virtualization(self):
        """Warn about virtualization without blocking Docker's own validation."""
        if platform.system() != "Windows":
            return

        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty VirtualizationFirmwareEnabled)",
            ],
            capture_output=True,
            text=True,
        )
        value = result.stdout.strip().lower()
        if result.returncode == 0 and value in {"false", "no"}:
            self.after(0, lambda: self.append_log(
                "[WARN] Windows reporta que no pudo confirmar la virtualización de hardware. "
                "La instalación continuará y Docker validará si puede iniciar realmente."
            ))
            return

        if result.returncode != 0 or value not in {"true", "yes"}:
            self.after(0, lambda: self.append_log(
                "[WARN] No se pudo confirmar el estado de virtualización; "
                "la instalación continuará y Docker validará el requisito."
            ))

    def find_docker_cli(self):
        candidates = []
        docker_from_path = shutil.which("docker")
        if docker_from_path:
            candidates.append(docker_from_path)
        if platform.system() == "Windows":
            program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
            local_app_data = os.environ.get("LOCALAPPDATA")
            if program_files:
                candidates.append(os.path.join(program_files, "Docker", "Docker", "resources", "bin", "docker.exe"))
                candidates.append(os.path.join(program_files, "Docker", "Docker", "resources", "docker.exe"))
                candidates.append(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe")
            if local_app_data:
                candidates.append(os.path.join(local_app_data, "Programs", "Docker", "resources", "bin", "docker.exe"))
                candidates.append(os.path.join(local_app_data, "Programs", "DockerDesktop", "resources", "bin", "docker.exe"))
        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate
        return None

    def find_offline_docker_installer(self):
        """Search for a locally bundled or adjacent Docker Desktop installer on Windows."""
        candidate_names = [
            "Docker Desktop Installer.exe",
            "DockerDesktopInstaller.exe",
            "DockerInstaller.exe",
            "docker-installer.exe",
        ]
        search_dirs = [
            os.path.dirname(os.path.abspath(sys.executable)),
            os.path.dirname(os.path.abspath(__file__)),
            os.getcwd(),
            getattr(sys, "_MEIPASS", ""),
            os.path.join(os.path.expanduser("~"), "Downloads"),
            os.environ.get("TEMP", tempfile.gettempdir()),
        ]
        for directory in search_dirs:
            if not directory or not os.path.isdir(directory):
                continue
            for name in candidate_names:
                candidate = os.path.join(directory, name)
                if os.path.isfile(candidate) and os.path.getsize(candidate) > 10_000_000:
                    return candidate
        return None

    def find_rustdesk_installed(self):
        """Check if RustDesk is already installed on Windows."""
        if platform.system() != "Windows":
            return None
        candidates = [
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "RustDesk", "RustDesk.exe"),
            os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "RustDesk", "RustDesk.exe"),
            r"C:\Program Files\RustDesk\RustDesk.exe",
        ]
        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate
        which_rd = shutil.which("rustdesk.exe") or shutil.which("RustDesk.exe")
        if which_rd and os.path.isfile(which_rd):
            return which_rd
        return None

    def find_offline_rustdesk_installer(self):
        """Search for a locally bundled or adjacent RustDesk installer executable on Windows."""
        search_dirs = [
            os.path.dirname(os.path.abspath(sys.executable)),
            os.path.dirname(os.path.abspath(__file__)),
            os.getcwd(),
            getattr(sys, "_MEIPASS", ""),
            os.path.join(os.path.expanduser("~"), "Downloads"),
        ]
        for directory in search_dirs:
            if not directory or not os.path.isdir(directory):
                continue
            try:
                for name in os.listdir(directory):
                    lower = name.lower()
                    if lower.startswith("rustdesk") and lower.endswith(".exe"):
                        candidate = os.path.join(directory, name)
                        if os.path.isfile(candidate) and os.path.getsize(candidate) > 5_000_000:
                            return candidate
            except OSError:
                continue
        return None

    @staticmethod
    def resolve_rustdesk_password_from_env(install_dir=None, app=None):
        """Resolve an existing unique unattended password or generate a fresh per-install one."""
        env_override = os.environ.get("NEOPOS_RUSTDESK_PASSWORD", "").strip()
        if env_override:
            return env_override
        if app is not None:
            cached = getattr(app, "_rustdesk_password", None)
            if isinstance(cached, str) and cached.strip() and cached.strip().lower() not in LEGACY_RUSTDESK_PASSWORDS:
                return cached.strip()

        candidate_dirs = []
        if isinstance(install_dir, str) and install_dir.strip():
            candidate_dirs.append(install_dir.strip())
        candidate_dirs.append(os.path.join(os.path.expanduser("~"), "NeoPOS"))
        candidate_dirs.append(LINUX_RUNTIME_DIR)
        for directory in candidate_dirs:
            env_path = os.path.join(directory, "local", "backend", ".env")
            values = NeoPOSInstaller._read_env_file(env_path)
            stored = values.get("RUSTDESK_UNATTENDED_PASSWORD", "").strip()
            if stored and stored.lower() not in LEGACY_RUSTDESK_PASSWORDS:
                if app is not None:
                    try:
                        app._rustdesk_password = stored
                    except Exception:
                        pass
                return stored

        generated = generate_rustdesk_password()
        if app is not None:
            try:
                app._rustdesk_password = generated
            except Exception:
                pass
        return generated

    def resolve_rustdesk_unattended_password(self, install_dir=None):
        """Instance wrapper returning the unique per-installation RustDesk unattended password."""
        return NeoPOSInstaller.resolve_rustdesk_password_from_env(install_dir=install_dir, app=self)

    @staticmethod
    def detect_rustdesk_id(rustdesk_exe):
        """Query the installed RustDesk client for its unique terminal ID."""
        if not rustdesk_exe or not os.path.isfile(rustdesk_exe):
            return ""
        try:
            res = subprocess.run(
                [rustdesk_exe, "--get-id"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode == 0:
                candidate = (res.stdout or "").strip()
                if re.fullmatch(r"[A-Za-z0-9_-]{6,32}", candidate):
                    return candidate
        except Exception:
            pass
        return ""

    def configure_rustdesk_unattended(self, rustdesk_exe, log_func=None, password=None, install_dir=None):
        """Configure RustDesk for unattended 1-click remote access using a unique per-install password."""
        if not rustdesk_exe or not os.path.isfile(rustdesk_exe):
            return
        log = log_func or (lambda m: None)
        try:
            resolved_password = (
                password.strip()
                if isinstance(password, str) and password.strip()
                else NeoPOSInstaller.resolve_rustdesk_password_from_env(install_dir=install_dir, app=self)
            )
            # 1. Configure unique unattended password (never shared globally across clients)
            subprocess.run(
                [rustdesk_exe, "--password", resolved_password],
                capture_output=True,
                text=True,
                timeout=15,
            )
            # 2. Allow password-based connection without requiring manual click approval
            subprocess.run(
                [rustdesk_exe, "--option", "approve-mode", "password"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            # 3. Allow both permanent password and temporary one-time password
            subprocess.run(
                [rustdesk_exe, "--option", "verification-method", "use-both-passwords"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            detected_id = NeoPOSInstaller.detect_rustdesk_id(rustdesk_exe)
            if detected_id:
                try:
                    self._rustdesk_id = detected_id
                except Exception:
                    pass
                log(f"[+] RustDesk configurado con clave única (ID: {detected_id}; visible solo para Super Admin en NeoPOS Cloud).")
            else:
                log("[+] RustDesk configurado con clave única para acceso desatendido (visible solo para Super Admin en NeoPOS Cloud).")
        except Exception as e:
            log(f"[!] No se pudo configurar el acceso desatendido de RustDesk: {e}")

    def ensure_rustdesk_installed(self, update_status=None):
        """Install and pre-configure RustDesk unattended remote support for Windows."""
        if platform.system() != "Windows":
            return

        def log(msg):
            if hasattr(self, "after") and callable(getattr(self, "after")):
                try:
                    self.after(0, lambda m=msg: self.append_log(f"[*] {m}"))
                    return
                except Exception:
                    pass
            if hasattr(self, "append_log") and callable(getattr(self, "append_log")):
                try:
                    self.append_log(f"[*] {msg}")
                    return
                except Exception:
                    pass
            print(f"[*] {msg}")

        def status(msg):
            if update_status:
                try:
                    update_status(msg)
                except Exception:
                    pass

        try:
            installed = self.find_rustdesk_installed()
            if installed:
                log(f"[+] Soporte Remoto (RustDesk) ya se encuentra instalado: {installed}")
                self.configure_rustdesk_unattended(installed, log)
                return

            status("Configurando Soporte Remoto (RustDesk)...")
            log("[*] Verificando instalador de RustDesk para asistencia remota...")

            temp_dir = os.environ.get("TEMP", tempfile.gettempdir())
            configured_installer = os.path.join(temp_dir, RUSTDESK_CONFIGURED_EXE_NAME)

            offline_installer = self.find_offline_rustdesk_installer()
            if offline_installer:
                log(f"[+] Instalador local de RustDesk encontrado: {offline_installer}")
                if os.path.abspath(offline_installer) != os.path.abspath(configured_installer):
                    shutil.copyfile(offline_installer, configured_installer)
            else:
                status("Descargando Soporte Remoto RustDesk preconfigurado...")
                log(f"[*] Descargando RustDesk desde: {RUSTDESK_WINDOWS_DOWNLOAD_URL}")
                try:
                    urllib.request.urlretrieve(
                        RUSTDESK_WINDOWS_DOWNLOAD_URL,
                        configured_installer,
                    )
                except Exception as dl_err:
                    log(f"[!] No se pudo descargar RustDesk ({dl_err}). Se omitirá la instalación de soporte remoto.")
                    return

            if not os.path.isfile(configured_installer):
                log("[!] No se encontró el ejecutable de RustDesk tras la descarga.")
                return

            status("Instalando Soporte Remoto (RustDesk) silenciosamente...")
            log(f"[*] Instalando RustDesk silencioso ({RUSTDESK_CONFIGURED_EXE_NAME} --silent-install)...")
            result = subprocess.run(
                [configured_installer, "--silent-install"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if result.returncode == 0:
                log("[+] Soporte Remoto (RustDesk) instalado y vinculado al servidor NeoPOS correctamente.")
                installed_exe = self.find_rustdesk_installed()
                if installed_exe:
                    self.configure_rustdesk_unattended(installed_exe, log)
            else:
                log(f"[!] RustDesk retornó código {result.returncode}. Detalle: {result.stderr.strip() or result.stdout.strip()}")
        except Exception as exc:
            log(f"[!] No fue posible instalar RustDesk: {exc}. Continuando con la instalación principal de NeoPOS.")

    @staticmethod
    def find_powershell():
        """Resolve Windows PowerShell even when the installer has a stale PATH."""
        candidates = [shutil.which("powershell.exe"), shutil.which("powershell")]
        system_root = os.environ.get("SystemRoot")
        if system_root:
            candidates.append(
                os.path.join(
                    system_root,
                    "System32",
                    "WindowsPowerShell",
                    "v1.0",
                    "powershell.exe",
                )
            )
        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate
        return None

    def ensure_windows_firewall_rules(self):
        """Ensure Windows Defender Firewall permits inbound LAN traffic on ports 5173 and 8080."""
        if platform.system() != "Windows":
            return False

        powershell = self.find_powershell()
        if not powershell:
            self.after(0, lambda: self.append_log(
                "[!] No se encontró PowerShell para verificar las reglas del Firewall LAN (puertos 5173, 8080)."
            ))
            return False

        rule_name = "NeoPOS_Local_LAN"
        ps_script = (
            "$ErrorActionPreference='SilentlyContinue'; "
            "$pub=@(Get-NetConnectionProfile | Where-Object { \"$($_.NetworkCategory)\" -eq 'Public' }); "
            "if($pub.Count -gt 0){Write-Output 'PUBLIC_PROFILE'}; "
            f"$r=Get-NetFirewallRule -Name '{rule_name}'; "
            "$isAdmin=([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator); "
            "if(-not $isAdmin){ if($r){Write-Output 'EXISTS_NO_ADMIN'} else {Write-Output 'MISSING_NO_ADMIN'}; exit 0 }; "
            "if(-not $r){ "
            f"New-NetFirewallRule -Name '{rule_name}' -DisplayName 'NeoPOS Local LAN Access' "
            "-Description 'Permite conexiones de tablets y terminales POS en la misma red Wi-Fi/LAN.' "
            "-Direction Inbound -Protocol TCP -LocalPort 5173,8080 -Action Allow -Profile Private,Domain -ErrorAction Stop | Out-Null; "
            "Write-Output 'CREATED' "
            "} else { "
            f"Set-NetFirewallRule -Name '{rule_name}' -Enabled True -Action Allow -Profile Private,Domain | Out-Null; "
            "Write-Output 'UPDATED' }"
        )
        try:
            result = subprocess.run(
                [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=30,
            )
            tokens = {line.strip() for line in (result.stdout or "").splitlines() if line.strip()}
            if "PUBLIC_PROFILE" in tokens:
                self.after(0, lambda: self.append_log(
                    "[WARN] Red Wi-Fi/Ethernet marcada como 'Pública' en Windows; cámbiala a 'Privada' para permitir tablets y otros PCs en LAN."
                ))
            if "CREATED" in tokens or "UPDATED" in tokens:
                self.after(0, lambda: self.append_log(
                    "[FIREWALL] Regla LAN NeoPOS_Local_LAN configurada (TCP 5173, 8080; perfiles Private,Domain)."
                ))
                return True
            if "EXISTS_NO_ADMIN" in tokens:
                self.after(0, lambda: self.append_log(
                    "[FIREWALL] Regla NeoPOS_Local_LAN ya presente en Windows Firewall."
                ))
                return True
            if "MISSING_NO_ADMIN" in tokens:
                self.after(0, lambda: self.append_log(
                    "[WARN] Sin permisos de Administrador para abrir Firewall LAN (TCP 5173, 8080). "
                    "Si otro PC o tablet no conecta, ejecuta como Admin: "
                    "New-NetFirewallRule -Name 'NeoPOS_Local_LAN' -DisplayName 'NeoPOS Local LAN Access' "
                    "-Direction Inbound -Protocol TCP -LocalPort 5173,8080 -Action Allow -Profile Private,Domain"
                ))
                return False
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip()
                self.after(0, lambda msg=detail: self.append_log(
                    f"[!] No se pudo verificar Windows Firewall automáticamente ({msg})."
                ))
            return False
        except Exception as exc:
            self.after(0, lambda err=str(exc): self.append_log(
                f"[!] Error configurando Windows Firewall LAN: {err}"
            ))
            return False

    @staticmethod
    def _read_lan_access_summary(install_dir):
        if not install_dir:
            return None
        info_path = os.path.join(install_dir, "backups", "network_info.json")
        if not os.path.isfile(info_path):
            return None
        try:
            with open(info_path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return None
            ip = str(data.get("ip") or "").strip()
            mdns = str(data.get("mdns") or "").strip()
            if not ip and not mdns:
                return None
            return {"ip": ip, "mdns": mdns}
        except Exception:
            return None

    def ensure_docker_ready(self, docker_cli):
        """Start the platform Docker service and wait for a usable daemon."""
        system = platform.system()
        if system == "Linux":
            self.ensure_linux_docker_ready(docker_cli)
            return

        if system == "Windows":
            docker_info = subprocess.run(
                [docker_cli, "info"], capture_output=True, text=True
            )
            if docker_info.returncode != 0:
                desktop_candidates = []
                if os.environ.get("ProgramFiles"):
                    desktop_candidates.append(
                        os.path.join(
                            os.environ["ProgramFiles"],
                            "Docker",
                            "Docker",
                            "Docker Desktop.exe",
                        )
                    )
                if os.environ.get("LOCALAPPDATA"):
                    desktop_candidates.append(
                        os.path.join(
                            os.environ["LOCALAPPDATA"],
                            "Programs",
                            "Docker",
                            "Docker Desktop.exe",
                        )
                    )
                    desktop_candidates.append(
                        os.path.join(
                            os.environ["LOCALAPPDATA"],
                            "Programs",
                            "DockerDesktop",
                            "Docker Desktop.exe",
                        )
                    )
                for desktop in desktop_candidates:
                    if os.path.exists(desktop):
                        self.after(0, lambda: self.append_log(
                            "[*] Iniciando Docker Desktop y esperando al daemon..."
                        ))
                        subprocess.Popen(
                            [desktop],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                        break

        attempts = max(1, DOCKER_READY_TIMEOUT_SECONDS // 2)
        for attempt in range(1, attempts + 1):
            result = subprocess.run(
                [docker_cli, "info"], capture_output=True, text=True
            )
            if result.returncode == 0:
                self.after(0, lambda: self.append_log("[+] Docker daemon disponible."))
                return
            self.after(0, lambda attempt=attempt: self.append_log(
                f"[*] Esperando a Docker Desktop... ({attempt}/{attempts})"
            ))
            time.sleep(2)

        details = (result.stderr or result.stdout).strip()
        raise RuntimeError(
            f"Docker Desktop está instalado, pero el daemon no respondió después de "
            f"{DOCKER_READY_TIMEOUT_SECONDS} segundos. "
            "Verifica que WSL2/virtualización estén habilitados y vuelve a ejecutar el instalador. "
            f"Detalle: {details}"
        )

    def ensure_linux_docker_ready(self, docker_cli):
        """Start Docker Engine and use sudo when the socket is not user-accessible."""
        direct_info = subprocess.run(
            [docker_cli, "info"], capture_output=True, text=True
        )
        if direct_info.returncode == 0:
            self._docker_requires_sudo = False
            self.ensure_docker_compose_available(docker_cli)
            self.after(0, lambda: self.append_log("[+] Docker Engine disponible."))
            return

        self.ensure_linux_admin_access()
        self.after(0, lambda: self.append_log(
            "[*] Docker Engine no está disponible para el usuario actual; "
            "intentando iniciar docker.service con permisos de administrador..."
        ))

        start_attempts = []
        for command in (["systemctl", "start", "docker"], ["service", "docker", "start"]):
            started = self.run_process(
                list(command),
                privileged=True,
                capture_output=True,
                text=True,
            )
            if started.returncode == 0:
                break
            start_attempts.append((started.stderr or started.stdout).strip())

        self._docker_requires_sudo = os.geteuid() != 0
        attempts = max(1, LINUX_DOCKER_READY_TIMEOUT_SECONDS // 2)
        last_result = direct_info
        for attempt in range(1, attempts + 1):
            last_result = self.run_docker_process(
                docker_cli,
                ["info"],
                capture_output=True,
                text=True,
            )
            if last_result.returncode == 0:
                self.ensure_docker_compose_available(docker_cli)
                self.after(0, lambda: self.append_log(
                    "[+] Docker Engine disponible con permisos de administrador."
                ))
                return

            self.after(0, lambda attempt=attempt: self.append_log(
                f"[*] Esperando a Docker Engine... ({attempt}/{attempts})"
            ))
            time.sleep(2)

        details = (last_result.stderr or last_result.stdout).strip()
        service_details = next((value for value in reversed(start_attempts) if value), "")
        if service_details:
            details = f"{details} Servicio: {service_details}".strip()
        raise RuntimeError(
            "Docker Engine está instalado, pero el daemon no respondió después de "
            f"{LINUX_DOCKER_READY_TIMEOUT_SECONDS} segundos. "
            "Verifica que docker.service exista y que el usuario tenga permisos sudo. "
            f"Detalle: {details}"
        )

    def ensure_docker_compose_available(self, docker_cli):
        compose = self.run_docker_process(
            docker_cli,
            ["compose", "version"],
            capture_output=True,
            text=True,
        )
        if compose.returncode != 0:
            details = (compose.stderr or compose.stdout).strip()
            raise RuntimeError(
                "Docker Engine está activo, pero Docker Compose v2 no está disponible. "
                "Instala el complemento docker-compose-v2 y vuelve a intentarlo. "
                f"Detalle: {details}"
            )

    @staticmethod
    def _trim_process_output(value, limit=12000):
        value = (value or "").strip()
        if len(value) <= limit:
            return value
        return "...\n" + value[-limit:]

    def wait_for_local_services(self, docker_cli, compose_file):
        """Wait until Compose reports every local service running and the UI answers."""
        compose = [
            docker_cli,
            "compose",
            "-p",
            "neopos-local",
            "-f",
            compose_file,
        ]
        deadline = time.monotonic() + LOCAL_SERVICES_READY_TIMEOUT_SECONDS
        last_details = ""

        while time.monotonic() < deadline:
            status = self.run_process(
                compose + ["ps", "--services", "--status", "running"],
                privileged=self._docker_requires_sudo,
                cwd=os.path.dirname(compose_file),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            running_services = {
                line.strip()
                for line in status.stdout.splitlines()
                if line.strip()
            }
            missing = LOCAL_COMPOSE_SERVICES - running_services
            last_details = self._trim_process_output(status.stderr or status.stdout)

            frontend_ready = False
            if not missing:
                try:
                    with urllib.request.urlopen(LOCAL_FRONTEND_URL, timeout=5) as response:
                        frontend_ready = 200 <= response.status < 500
                except (OSError, urllib.error.URLError):
                    frontend_ready = False

            if status.returncode == 0 and not missing and frontend_ready:
                self.after(0, lambda: self.append_log(
                    "[+] NeoPOS Local está disponible: todos los servicios están activos "
                    "y el frontend responde en http://localhost:5173."
                ))
                return

            elapsed = LOCAL_SERVICES_READY_TIMEOUT_SECONDS - max(
                0, int(deadline - time.monotonic())
            )
            if elapsed == 0 or elapsed % 10 == 0:
                missing_text = ", ".join(sorted(missing)) or "frontend aún no responde"
                self.after(0, lambda missing_text=missing_text: self.append_log(
                    f"[*] Esperando servicios NeoPOS Local ({missing_text})..."
                ))
            time.sleep(2)

        diagnostics = self.run_process(
            compose + ["ps", "-a"],
            privileged=self._docker_requires_sudo,
            cwd=os.path.dirname(compose_file),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        logs = self.run_process(
            compose + ["logs", "--tail", "80"],
            privileged=self._docker_requires_sudo,
            cwd=os.path.dirname(compose_file),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        diagnostic_text = self._trim_process_output(
            diagnostics.stdout or diagnostics.stderr
        )
        log_text = self._trim_process_output(logs.stdout or logs.stderr)
        raise RuntimeError(
            "Docker Compose terminó, pero NeoPOS Local no quedó listo después de "
            f"{LOCAL_SERVICES_READY_TIMEOUT_SECONDS} segundos.\n\n"
            f"Estado de contenedores:\n{diagnostic_text or last_details or 'sin salida'}\n\n"
            f"Últimos logs:\n{log_text or 'sin salida'}"
        )

    def ask_confirmation(self, title, message):
        decision = {"confirmed": False}
        completed = threading.Event()

        def prompt():
            decision["confirmed"] = messagebox.askyesno(title, message)
            completed.set()

        self.after(0, prompt)
        completed.wait()
        return decision["confirmed"]

    @staticmethod
    def read_manifest_from_zip(zip_ref):
        try:
            with zip_ref.open("release-manifest.json") as manifest_file:
                return json.loads(manifest_file.read().decode("utf-8"))
        except (KeyError, OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {
                "app_version": "legacy",
                "database_migration": "unknown",
                "breaking_changes": True,
                "release_notes": "El paquete no incluye información de migración.",
            }

    @staticmethod
    def read_installed_manifest(install_dir):
        manifest_path = os.path.join(install_dir, "release-manifest.json")
        if not os.path.exists(manifest_path):
            return None
        try:
            with open(manifest_path, "r", encoding="utf-8") as manifest_file:
                return json.load(manifest_file)
        except (OSError, json.JSONDecodeError):
            return None

    @classmethod
    def read_manifest_from_archive(cls, archive_path):
        try:
            with zipfile.ZipFile(archive_path, "r") as zip_ref:
                cls.validate_release_zip(zip_ref, os.path.basename(archive_path))
                return cls.read_manifest_from_zip(zip_ref)
        except zipfile.BadZipFile as error:
            raise RuntimeError(f"El archivo de producción no es un ZIP válido: {error}") from error

    @classmethod
    def is_stable_release_version(cls, version_str: str) -> bool:
        """Validate if a version string is considered a stable release.
        Stable releases must be v1.X.XX or vX.1.XX+, and must ignore unstable builds like vX.X.12 or -test/-rc suffixes.
        """
        if not version_str or not isinstance(version_str, str):
            return False
        v = version_str.strip().lstrip("v")
        if re.search(r'(\.12$|-test|-rc|-beta|-alpha)', v, re.IGNORECASE):
            return False
        parts = v.split(".")
        if len(parts) >= 2:
            try:
                major = int(parts[0])
                minor = int(parts[1])
                return major >= 1 or minor >= 1
            except ValueError:
                return False
        return False

    def check_update_before_download(self, install_dir, bundled_manifest=None):
        """Check update compatibility using the embedded release when available."""
        existing_compose = os.path.join(install_dir, "docker-compose.yml")
        if not os.path.exists(existing_compose):
            return

        current_manifest = self.read_installed_manifest(install_dir) or {
            "app_version": "legacy",
            "database_migration": "unknown",
        }
        current_version = current_manifest.get("app_version", "legacy")
        self.after(0, lambda: self.append_log(
            "[*] Verificando compatibilidad de la actualización antes de instalarla..."
        ))

        if bundled_manifest is not None:
            remote_manifest = bundled_manifest
        else:
            try:
                with urllib.request.urlopen(NEOPOS_LOCAL_MANIFEST_URL, timeout=30) as response:
                    remote_manifest = json.loads(response.read().decode("utf-8"))
                if not isinstance(remote_manifest, dict):
                    raise ValueError("el manifiesto remoto no tiene un objeto JSON válido")
            except Exception as error:
                raise RuntimeError(
                    "No se pudo verificar la compatibilidad de la actualización antes de instalarla. "
                    "La instalación existente se dejó intacta. "
                    f"URL: {NEOPOS_LOCAL_MANIFEST_URL}. Motivo: {error}"
                ) from error

        new_version = remote_manifest.get("app_version", "unknown")
        migration_type = remote_manifest.get("database_migration", "unknown")
        breaking = bool(remote_manifest.get("breaking_changes", False)) or migration_type == "breaking"
        self.after(0, lambda: self.append_log(
            f"[*] Versión instalada: {current_version}; versión disponible: {new_version} "
            f"(migración: {migration_type})"
        ))

        if not self.is_stable_release_version(new_version):
            self.after(0, lambda: self.append_log(
                f"[*] La versión {new_version} fue ignorada (la política de estabilidad ignora versiones .12 e inestables)."
            ))
            return

        if not breaking:
            return

        notes = remote_manifest.get(
            "release_notes", "La versión declara cambios incompatibles."
        )
        confirmed = self.ask_confirmation(
            "Actualización con cambios incompatibles",
            f"La versión {new_version} declara cambios potencialmente incompatibles.\n\n"
            f"{notes}\n\n"
            "Todavía no se descargará ni modificará la instalación. "
            "¿Deseas continuar?",
        )
        if not confirmed:
            raise RuntimeError("Actualización cancelada por el usuario antes de descargarla.")
        self.confirmed_breaking_version = new_version

    def backup_database(self, install_dir):
        compose_file = os.path.join(install_dir, "docker-compose.yml")
        if not os.path.exists(compose_file):
            return
        compose_file_args = ["-f", compose_file]
        override_file = os.path.join(install_dir, "docker-compose.override.yml")
        if os.path.isfile(override_file):
            compose_file_args.extend(["-f", override_file])

        docker_cli = self.find_docker_cli()
        if not docker_cli:
            raise RuntimeError("No se encontró Docker para respaldar la base de datos antes de actualizar.")

        backup_dir = os.path.join(install_dir, "backups")
        os.makedirs(backup_dir, exist_ok=True)
        if platform.system() != "Windows":
            os.chmod(backup_dir, 0o700)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_file = os.path.join(backup_dir, f"pos-{timestamp}.sql")

        start_db = self.run_docker_process(
            docker_cli,
            ["compose", "-p", "neopos-local", *compose_file_args, "up", "-d", "postgres"],
            capture_output=True,
            text=True,
        )
        if start_db.returncode != 0:
            raise RuntimeError(
                "No se pudo iniciar PostgreSQL para crear el respaldo. "
                f"{(start_db.stderr or start_db.stdout).strip()}"
            )

        dump = None
        for _ in range(30):
            dump = self.run_docker_process(
                docker_cli,
                [
                    "compose",
                    "-p",
                    "neopos-local",
                    *compose_file_args,
                    "exec",
                    "-T",
                    "postgres",
                    "pg_dump",
                    "-U",
                    "pos",
                    "-d",
                    "pos",
                ],
                capture_output=True,
            )
            if dump.returncode == 0 and dump.stdout:
                break
            time.sleep(2)
        if dump is None or dump.returncode != 0 or not dump.stdout:
            details = dump.stderr.decode("utf-8", errors="replace").strip() if dump else "sin respuesta de pg_dump"
            raise RuntimeError(f"No se pudo crear el respaldo de PostgreSQL. {details}")

        descriptor, partial_backup = tempfile.mkstemp(
            prefix=f".pos-{timestamp}-", suffix=".sql.partial", dir=backup_dir
        )
        try:
            if platform.system() != "Windows":
                os.chmod(partial_backup, 0o600)
            with os.fdopen(descriptor, "wb") as backup:
                backup.write(dump.stdout)
                backup.flush()
                os.fsync(backup.fileno())
            if os.path.getsize(partial_backup) != len(dump.stdout):
                raise RuntimeError("El respaldo quedó incompleto en el disco.")
            os.replace(partial_backup, backup_file)
        except Exception as error:
            try:
                if os.path.exists(partial_backup):
                    os.unlink(partial_backup)
            except OSError:
                pass
            raise RuntimeError(
                "No se pudo guardar de forma segura el respaldo; la actualización fue cancelada. "
                f"{error}"
            ) from error
        self.after(0, lambda: self.append_log(f"[+] Respaldo de base de datos creado: {backup_file}"))

    def prepare_update(self, install_dir, zip_ref):
        existing_compose = os.path.join(install_dir, "docker-compose.yml")
        if not os.path.exists(existing_compose):
            return

        new_manifest = self.read_manifest_from_zip(zip_ref)
        try:
            with open(existing_compose, "r", encoding="utf-8") as current_compose:
                current_compose_text = current_compose.read()
            new_compose_text = zip_ref.read("docker-compose.yml").decode("utf-8")
        except (OSError, KeyError, UnicodeDecodeError) as error:
            raise RuntimeError(
                "No se pudo comprobar la configuración persistente antes de actualizar: "
                f"{error}"
            ) from error

        for mount in PERSISTENT_VOLUME_MOUNTS:
            if mount not in current_compose_text or mount not in new_compose_text:
                raise RuntimeError(
                    "Actualización detenida para proteger la información: el compose actual "
                    "y el nuevo deben conservar los volúmenes nombrados de PostgreSQL y MinIO."
                )
        current_manifest = self.read_installed_manifest(install_dir) or {
            "app_version": "legacy",
            "database_migration": "unknown",
        }
        current_version = current_manifest.get("app_version", "legacy")
        new_version = new_manifest.get("app_version", "unknown")
        migration_type = new_manifest.get("database_migration", "unknown")
        breaking = bool(new_manifest.get("breaking_changes", False)) or migration_type == "breaking"

        self.after(0, lambda: self.append_log(
            f"[*] Actualización detectada: {current_version} -> {new_version} "
            f"(migración: {migration_type})"
        ))
        if breaking and new_version != self.confirmed_breaking_version:
            notes = new_manifest.get("release_notes", "La versión declara cambios incompatibles.")
            confirmed = self.ask_confirmation(
                "Actualización con cambios incompatibles",
                f"La versión {new_version} declara cambios potencialmente incompatibles.\n\n"
                f"{notes}\n\nSe creará un respaldo antes de continuar. ¿Deseas aplicar la actualización?",
            )
            if not confirmed:
                raise RuntimeError("Actualización cancelada por el usuario antes de modificar la instalación.")

        self.backup_database(install_dir)
        self.after(0, lambda: self.append_log(
            "[+] Protección de datos: se conservarán los volúmenes Docker postgres-data y minio-data. "
            "La actualización no ejecuta 'docker compose down -v'."
        ))

    def run_installation_task(self, target_type):
        try:
            def update_status(msg):
                self.after(0, lambda: self.progress_label.configure(text=msg))
                self.after(0, lambda: self.append_log(f"[*] {msg}"))

            # 1. Install Dependencies (Docker)
            update_status("Verificando dependencias (Docker)...")
            system = platform.system()
            self.after(0, lambda: self.append_log(f"[*] SO detectado: {system}"))

            self.verify_windows_virtualization()
            if system == "Linux":
                update_status("Solicitando permisos de administrador para Linux...")
                self.ensure_linux_admin_access()

            docker_cli = self.find_docker_cli()
            docker_available = False
            if docker_cli:
                result = subprocess.run([docker_cli, "--version"], capture_output=True, text=True)
                docker_available = result.returncode == 0

            if system == "Windows" and not docker_available:
                local_installer = self.find_offline_docker_installer()
                installer_path = local_installer
                if installer_path:
                    self.after(0, lambda p=installer_path: self.append_log(
                        f"[+] Instalador de Docker encontrado localmente (Modo Offline): {p}"
                    ))
                    update_status("Instalando Docker Desktop desde archivo local...")
                else:
                    update_status("Descargando Docker Desktop (esto tomará unos minutos)...")
                    installer_path = os.path.join(os.environ.get("TEMP", tempfile.gettempdir()), "DockerInstaller.exe")
                    try:
                        urllib.request.urlretrieve(
                            "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe",
                            installer_path,
                        )
                    except Exception as download_error:
                        raise RuntimeError(
                            "No se encontró Docker instalado ni se pudo descargar desde internet.\n"
                            "Para instalar sin conexión a internet, coloca el archivo 'Docker Desktop Installer.exe' "
                            f"en la misma carpeta del instalador y vuelve a intentarlo.\nError: {download_error}"
                        ) from download_error

                update_status("Instalando Docker Desktop silenciosamente...")
                try:
                    subprocess.run([installer_path, "install", "--quiet", "--accept-license"], check=True)
                except subprocess.CalledProcessError:
                    subprocess.run([installer_path, "install", "--quiet"], check=True)
                
                update_status("Docker instalado correctamente.")
                time.sleep(3)
                docker_cli = self.find_docker_cli()
                if not docker_cli:
                    raise RuntimeError(
                        "Docker Desktop se instaló, pero Windows todavía no expone docker.exe. "
                        "Reinicia Windows y vuelve a ejecutar el instalador."
                    )
            elif system == "Linux" and not docker_available:
                    update_status("Instalando Docker Engine mediante apt...")
                    self.run_process(
                        ["apt-get", "update"],
                        privileged=True,
                        check=True,
                    )
                    self.run_process(
                        ["apt-get", "install", "-y", "docker.io", "docker-compose-v2"],
                        privileged=True,
                        check=True,
                    )
                    docker_cli = self.find_docker_cli()
                    if not docker_cli:
                        raise RuntimeError("Docker se instaló, pero no se encontró el comando docker.")
            elif docker_available:
                self.after(0, lambda: self.append_log("[+] Docker ya se encuentra instalado."))
            else:
                raise RuntimeError(f"Sistema operativo no soportado: {system}")

            self.ensure_docker_ready(docker_cli)

            # 1.1 Support Tools (RustDesk Remote Access)
            if system == "Windows":
                self.ensure_rustdesk_installed(update_status)

            # 2. Deploy NeoPOS. The production package is embedded in the
            # installer; downloading is only a compatibility fallback for old
            # executables built before the package was bundled.
            update_status("Preparando la build de producción de NeoPOS...")

            install_dir = os.path.join(os.path.expanduser("~"), "NeoPOS")
            bundled_release = self.find_bundled_release()
            bundled_manifest = None
            if bundled_release:
                self.validate_release_file(bundled_release)
                bundled_manifest = self.read_manifest_from_archive(bundled_release)
                self.after(0, lambda: self.append_log(
                    f"[+] Build de producción incluida en el instalador: {bundled_release}"
                ))
            self.check_update_before_download(install_dir, bundled_manifest)

            release_path = bundled_release
            temporary_release = None
            if release_path is None:
                update_status("Descargando build de producción desde GitHub...")
                temporary_release = os.path.join(
                    os.environ.get("TEMP", tempfile.gettempdir()),
                    "neopos-local.zip",
                )
                if os.path.exists(temporary_release):
                    os.remove(temporary_release)
                if not NEOPOS_LOCAL_RELEASE_URL.startswith("https://"):
                    raise RuntimeError("URL de descarga insegura: solo se permite HTTPS.")
                try:
                    urllib.request.urlretrieve(NEOPOS_LOCAL_RELEASE_URL, temporary_release)
                except Exception as error:
                    raise RuntimeError(
                        "No se pudo obtener la build de producción de NeoPOS. "
                        f"URL: {NEOPOS_LOCAL_RELEASE_URL}. Motivo: {error}"
                    ) from error
                expected_sha = os.environ.get("NEOPOS_LOCAL_SHA256", "").strip().lower()
                if expected_sha:
                    actual_sha = hashlib.sha256(open(temporary_release, "rb").read()).hexdigest().lower()
                    if actual_sha != expected_sha:
                        os.remove(temporary_release)
                        raise RuntimeError(f"Checksum SHA-256 inválido para la descarga (esperado {expected_sha}, obtenido {actual_sha}).")
                release_path = temporary_release

            self.validate_release_file(release_path)
            update_status("Descomprimiendo la build de producción...")
            os.makedirs(install_dir, exist_ok=True)
            self.install_dir = install_dir
            with zipfile.ZipFile(release_path, "r") as zip_ref:
                self.validate_release_zip(zip_ref, os.path.basename(release_path))
                self.prepare_update(install_dir, zip_ref)
                with tempfile.TemporaryDirectory(prefix="neopos-release-") as extraction_dir:
                    zip_ref.extractall(extraction_dir)
                    self.validate_extracted_release(extraction_dir)
                    shutil.copytree(extraction_dir, install_dir, dirs_exist_ok=True)
            self.validate_extracted_release(install_dir)
            self.ensure_runtime_environment(install_dir)
            if temporary_release and os.path.exists(temporary_release):
                os.remove(temporary_release)
            self.after(0, lambda: self.append_log(f"[+] Archivos extraídos en: {install_dir}"))
            self.ensure_release_images(docker_cli, install_dir)
            
            update_status(f"Iniciando servicios de backend ({target_type})...")
            
            if platform.system() == "Windows" and os.path.exists(os.path.join(install_dir, "start.ps1")):
                self.after(0, lambda: self.append_log("[*] Ejecutando start.ps1 en Windows..."))
                powershell = self.find_powershell()
                if not powershell:
                    raise RuntimeError(
                        "No se encontró Windows PowerShell para iniciar NeoPOS Local."
                    )

                process_env = os.environ.copy()
                docker_directory = os.path.dirname(docker_cli)
                process_env["PATH"] = os.pathsep.join(
                    [docker_directory, process_env.get("PATH", "")]
                )
                start_returncode = self.run_streaming_process(
                    [
                        powershell,
                        "-NoProfile",
                        "-NonInteractive",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        os.path.join(install_dir, "start.ps1"),
                        "--local",
                        "--prod",
                        "--no-logs",
                    ],
                    cwd=install_dir,
                    env=process_env,
                )
                if start_returncode != 0:
                    raise RuntimeError(
                        "start.ps1 no pudo iniciar NeoPOS Local "
                        f"(código {start_returncode}). Revisa los logs para ver la salida completa."
                    )

                self.wait_for_local_services(
                    docker_cli,
                    os.path.join(install_dir, "docker-compose.yml"),
                )
                self.ensure_windows_firewall_rules()
                self.after(0, lambda: self.append_log("[*] Configurando recuperación automática de servicios..."))
                self.register_windows_autostart(install_dir)
                self.create_windows_shortcuts(install_dir)
            elif platform.system() == "Linux" and os.path.exists(os.path.join(install_dir, "docker-compose.yml")):
                self.after(0, lambda: self.append_log("[*] Instalando runtime protegido e iniciando servicios Linux..."))
                self.register_linux_autostart(install_dir)
                self.create_linux_shortcuts(install_dir)
            else:
                raise RuntimeError(
                    "La release no contiene un script de inicio compatible "
                    f"con el sistema operativo {platform.system()}."
                )

            # 3. Finish
            self.after(0, self.finish_installation)
        except Exception as e:
            self.after(0, lambda error=str(e): self.finish_with_error(
                "Error de Instalación", f"Hubo un problema: {error}"
            ))
        finally:
            self.clear_linux_admin_access()

    def install_app(self):
        response = messagebox.askyesno(
            "Instalar NeoPOS",
            "Se instalarán o actualizarán Docker y todos los servicios de NeoPOS Local. ¿Continuar?",
        )
        if response:
            self.show_progress()
            threading.Thread(target=self.run_installation_task, args=("Desktop App",), daemon=True).start()

    def install_web(self):
        response = messagebox.askyesno(
            "Instalar NeoPOS",
            "Se instalarán o actualizarán Docker y todos los servicios de NeoPOS Local. ¿Continuar?",
        )
        if response:
            self.show_progress()
            threading.Thread(target=self.run_installation_task, args=("Web App",), daemon=True).start()

    def start_services(self):
        response = messagebox.askyesno(
            "Iniciar NeoPOS",
            "Se usarán los archivos existentes en la carpeta NeoPOS y se levantarán "
            "los servicios en modo producción. ¿Continuar?",
        )
        if response:
            self.show_progress()
            threading.Thread(target=self.run_services_task, daemon=True).start()

    def run_services_task(self):
        """Start or repair an already downloaded NeoPOS installation."""
        try:
            def update_status(msg):
                self.after(0, lambda: self.progress_label.configure(text=msg))
                self.after(0, lambda: self.append_log(f"[*] {msg}"))

            install_dir = os.path.join(os.path.expanduser("~"), "NeoPOS")
            start_script = os.path.join(install_dir, "start.ps1")
            compose_file = os.path.join(install_dir, "docker-compose.yml")
            if not os.path.exists(start_script) or not os.path.exists(compose_file):
                raise RuntimeError(
                    f"No se encontró una instalación completa en {install_dir}. "
                    "Usa primero el botón Instalar / Actualizar NeoPOS."
                )

            update_status(f"Verificando instalación existente en {install_dir}...")
            self.verify_windows_virtualization()
            if platform.system() == "Linux":
                update_status("Solicitando permisos de administrador para Linux...")
                self.ensure_linux_admin_access()
            docker_cli = self.find_docker_cli()
            if not docker_cli:
                raise RuntimeError("No se encontró Docker. Usa primero el botón de instalación.")
            self.ensure_docker_ready(docker_cli)
            self.ensure_runtime_environment(install_dir)
            self.ensure_release_images(docker_cli, install_dir)

            if platform.system() == "Windows":
                powershell = self.find_powershell()
                if not powershell:
                    raise RuntimeError("No se encontró Windows PowerShell para iniciar NeoPOS Local.")
                update_status("Construyendo e iniciando los servicios locales...")
                process_env = os.environ.copy()
                process_env["PATH"] = os.pathsep.join(
                    [os.path.dirname(docker_cli), process_env.get("PATH", "")]
                )
                returncode = self.run_streaming_process(
                    [
                        powershell,
                        "-NoProfile",
                        "-NonInteractive",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        start_script,
                        "--local",
                        "--prod",
                        "--no-logs",
                    ],
                    cwd=install_dir,
                    env=process_env,
                )
                if returncode != 0:
                    raise RuntimeError(
                        f"start.ps1 no pudo iniciar NeoPOS Local (código {returncode}). "
                        "Revisa los logs para ver la salida completa."
                    )
                self.wait_for_local_services(docker_cli, compose_file)
                self.ensure_windows_firewall_rules()
                self.register_windows_autostart(install_dir)
                self.create_windows_shortcuts(install_dir)
            elif platform.system() == "Linux":
                update_status("Actualizando el runtime protegido e iniciando los servicios locales...")
                self.register_linux_autostart(install_dir)
                self.create_linux_shortcuts(install_dir)
            else:
                raise RuntimeError(f"Sistema operativo no soportado: {platform.system()}")

            self.after(0, self.finish_installation)
        except Exception as error:
            self.after(0, lambda message=str(error): self.finish_with_error(
                "Error al iniciar NeoPOS",
                f"No se pudieron iniciar los servicios: {message}",
            ))
        finally:
            self.clear_linux_admin_access()

    def finish_installation(self):
        self.task_running = False
        self.progressbar.stop()
        credentials_file = self.credentials_path
        credentials_hint = ""
        if self.local_credentials:
            credentials_hint = (
                "\n\nCredenciales locales iniciales:\n"
                f"Administrador: {self.local_credentials.get('ADMIN_EMAIL', '')}\n"
                f"Contraseña: {self.local_credentials.get('ADMIN_PASSWORD', '')}\n\n"
                f"Cajero: {self.local_credentials.get('CASHIER_EMAIL', '')}\n"
                f"Contraseña: {self.local_credentials.get('CASHIER_PASSWORD', '')}"
            )
        if credentials_file and os.path.exists(credentials_file):
            credentials_hint += f"\n\nArchivo protegido: {credentials_file}"
            self.open_credentials_btn.configure(state="normal")
        lan_hint = ""
        install_path_var = getattr(self, "install_path", None)
        install_dir = install_path_var.get().strip() if install_path_var is not None else ""
        lan_info = self._read_lan_access_summary(install_dir)
        if lan_info:
            if lan_info.get("ip"):
                lan_hint += f"\n\nAcceso desde otros PCs / tablets (IP directa): http://{lan_info['ip']}:5173"
            if lan_info.get("mdns"):
                lan_hint += f"\nNombre local (mDNS si la red lo soporta): http://{lan_info['mdns']}:5173"
        self.progress_label.configure(text="Instalación completada")
        self.close_btn.configure(state="normal")
        messagebox.showinfo(
            "NeoPOS instalado",
            "Instalación completa. NeoPOS Local está disponible en http://localhost:5173. "
            "La licencia se activa dentro del programa y luego completarás la configuración guiada (/setup)."
            + lan_hint
            + credentials_hint,
        )
        webbrowser.open("http://localhost:5173")

if __name__ == "__main__":
    app = NeoPOSInstaller()
    app.mainloop()
