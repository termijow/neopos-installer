#!/usr/bin/env bash
# NeoPOS Local - Actualizador puro en Bash para Linux (sin Python / sin requisitos AVX)
# Compatible con CPUs x86-64 baseline (ej. Intel Pentium B950) y preserva .env,
# volúmenes PostgreSQL/MinIO, backups y docker-compose.override.yml.
set -euo pipefail

ZIP_PATH="${1:-./neopos-local.zip}"
INSTALL_DIR="${2:-${NEOPOS_DIR:-$HOME/NeoPOS}}"
RUNTIME_DIR="/opt/neopos-local"
SYSTEMD_UNIT="/etc/systemd/system/neopos-local.service"
PROJECT_NAME="neopos-local"

if [[ ! -f "$ZIP_PATH" ]]; then
  echo "[ERROR] No se encontró el paquete: $ZIP_PATH"
  echo "Uso: bash $0 /ruta/a/neopos-local.zip [directorio_instalacion]"
  exit 1
fi

for cmd in docker unzip; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "[ERROR] Falta el comando requerido: $cmd"
    exit 1
  fi
done

SUDO=""
if [[ "$(id -u)" -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
  SUDO="sudo"
fi

DOCKER_CMD="docker"
if ! docker info >/dev/null 2>&1; then
  if [[ -n "$SUDO" ]] && $SUDO docker info >/dev/null 2>&1; then
    DOCKER_CMD="$SUDO docker"
  else
    echo "[ERROR] No se puede conectar al daemon de Docker. Verifica que docker.service esté activo."
    exit 1
  fi
fi

mkdir -p "$INSTALL_DIR/backups" "$INSTALL_DIR/local/backend"

# 1. Respaldo obligatorio de PostgreSQL antes de tocar nada
PG_CONTAINER="$($DOCKER_CMD ps -q --filter "name=${PROJECT_NAME}-postgres" | head -n 1 || true)"
if [[ -n "$PG_CONTAINER" ]]; then
  TS="$(date +%Y%m%d-%H%M%S)"
  BACKUP_FILE="$INSTALL_DIR/backups/pre-update-${TS}.sql"
  echo "[*] Creando respaldo de PostgreSQL en $BACKUP_FILE ..."
  $DOCKER_CMD exec "$PG_CONTAINER" pg_dump -U pos -d pos > "$BACKUP_FILE"
  BACKUP_SIZE="$(stat -c%s "$BACKUP_FILE" 2>/dev/null || echo 0)"
  if [[ "$BACKUP_SIZE" -lt 1024 ]]; then
    echo "[ERROR] El respaldo de PostgreSQL parece vacío ($BACKUP_SIZE bytes). Actualización abortada."
    exit 1
  fi
  echo "[+] Respaldo verificado ($BACKUP_SIZE bytes)."
  [[ -f "$INSTALL_DIR/.env" ]] && cp -f "$INSTALL_DIR/.env" "$INSTALL_DIR/backups/.env.bak-${TS}"
  [[ -f "$INSTALL_DIR/local/backend/.env" ]] && cp -f "$INSTALL_DIR/local/backend/.env" "$INSTALL_DIR/backups/backend.env.bak-${TS}"
else
  echo "[WARN] No se detectó un contenedor ${PROJECT_NAME}-postgres activo (instalación nueva o detenida)."
fi

# 2. Extraer paquete en carpeta temporal
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
echo "[*] Extrayendo $ZIP_PATH ..."
unzip -q "$ZIP_PATH" -d "$TMP_DIR"

if [[ ! -f "$TMP_DIR/docker-compose.yml" ]]; then
  echo "[ERROR] El ZIP no contiene docker-compose.yml válido."
  exit 1
fi

# 3. Cargar imágenes Docker locales
if [[ -d "$TMP_DIR/images" ]]; then
  for tar_file in "$TMP_DIR"/images/*.tar; do
    [[ -f "$tar_file" ]] || continue
    echo "[*] Cargando imagen Docker: $(basename "$tar_file") ..."
    $DOCKER_CMD load -i "$tar_file"
  done
fi

# 4. Actualizar archivos de runtime SIN tocar .env, backups ni docker-compose.override.yml
echo "[*] Actualizando archivos en $INSTALL_DIR (preservando .env, backups y docker-compose.override.yml)..."
for f in docker-compose.yml start.sh start.ps1 Abrir_NeoPOS.sh Abrir_NeoPOS.bat Actualizar_IP.bat init.sql release-manifest.json release-images.json; do
  if [[ -f "$TMP_DIR/$f" ]]; then
    cp -f "$TMP_DIR/$f" "$INSTALL_DIR/$f"
    [[ "$f" == *.sh ]] && chmod +x "$INSTALL_DIR/$f"
  fi
done

if [[ -d "$TMP_DIR/scripts" ]]; then
  mkdir -p "$INSTALL_DIR/scripts"
  cp -rf "$TMP_DIR/scripts/." "$INSTALL_DIR/scripts/"
  chmod +x "$INSTALL_DIR"/scripts/*.sh 2>/dev/null || true
fi

if [[ -f "$TMP_DIR/local/backend/.env.example" ]]; then
  cp -f "$TMP_DIR/local/backend/.env.example" "$INSTALL_DIR/local/backend/.env.example"
fi

# 5. Actualizar APP_VERSION en local/backend/.env preservando credenciales
NEW_VERSION=""
if [[ -f "$INSTALL_DIR/release-manifest.json" ]]; then
  NEW_VERSION="$(sed -n 's/.*"app_version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$INSTALL_DIR/release-manifest.json" | head -n 1 || true)"
fi
if [[ -n "$NEW_VERSION" && -f "$INSTALL_DIR/local/backend/.env" ]]; then
  if grep -q '^APP_VERSION=' "$INSTALL_DIR/local/backend/.env"; then
    sed -i "s|^APP_VERSION=.*|APP_VERSION=${NEW_VERSION}|" "$INSTALL_DIR/local/backend/.env"
  else
    printf '\nAPP_VERSION=%s\n' "$NEW_VERSION" >> "$INSTALL_DIR/local/backend/.env"
  fi
  echo "[+] APP_VERSION actualizado a ${NEW_VERSION}."
fi

# 6. Sincronizar runtime protegido /opt/neopos-local si existe systemd, preservando docker-compose.override.yml
if [[ -d "$RUNTIME_DIR" || -f "$SYSTEMD_UNIT" ]]; then
  echo "[*] Actualizando runtime protegido en $RUNTIME_DIR ..."
  $SUDO install -d -o root -g root -m 0750 "$RUNTIME_DIR" "$RUNTIME_DIR/local/backend"
  $SUDO install -o root -g root -m 0644 "$INSTALL_DIR/docker-compose.yml" "$RUNTIME_DIR/docker-compose.yml"
  [[ -f "$INSTALL_DIR/init.sql" ]] && $SUDO install -o root -g root -m 0644 "$INSTALL_DIR/init.sql" "$RUNTIME_DIR/init.sql"
  [[ -f "$INSTALL_DIR/.env" ]] && $SUDO install -o root -g root -m 0600 "$INSTALL_DIR/.env" "$RUNTIME_DIR/.env"
  [[ -f "$INSTALL_DIR/local/backend/.env" ]] && $SUDO install -o root -g root -m 0600 "$INSTALL_DIR/local/backend/.env" "$RUNTIME_DIR/local/backend/.env"
  if [[ -f "$INSTALL_DIR/docker-compose.override.yml" ]]; then
    $SUDO install -o root -g root -m 0644 "$INSTALL_DIR/docker-compose.override.yml" "$RUNTIME_DIR/docker-compose.override.yml"
  fi

  COMPOSE_ARGS="-f ${RUNTIME_DIR}/docker-compose.yml"
  if [[ -f "$RUNTIME_DIR/docker-compose.override.yml" ]]; then
    COMPOSE_ARGS="${COMPOSE_ARGS} -f ${RUNTIME_DIR}/docker-compose.override.yml"
    echo "[+] docker-compose.override.yml detectado y preservado en $RUNTIME_DIR."
  fi

  UNIT_TMP="$(mktemp)"
  cat > "$UNIT_TMP" <<EOF
[Unit]
Description=NeoPOS Local Services
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
WorkingDirectory=${RUNTIME_DIR}
ExecStart=/usr/bin/docker compose --profile linux-mdns -p ${PROJECT_NAME} ${COMPOSE_ARGS} up -d --remove-orphans
ExecStop=/usr/bin/docker compose --profile linux-mdns -p ${PROJECT_NAME} ${COMPOSE_ARGS} stop
RemainAfterExit=yes
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict

[Install]
WantedBy=multi-user.target
EOF
  $SUDO install -o root -g root -m 0644 "$UNIT_TMP" "$SYSTEMD_UNIT"
  rm -f "$UNIT_TMP"
  $SUDO systemctl daemon-reload
  $SUDO systemctl restart neopos-local.service
else
  echo "[*] Levantando contenedores desde $INSTALL_DIR ..."
  COMPOSE_FILES=(-f "$INSTALL_DIR/docker-compose.yml")
  if [[ -f "$INSTALL_DIR/docker-compose.override.yml" ]]; then
    COMPOSE_FILES+=(-f "$INSTALL_DIR/docker-compose.override.yml")
    echo "[+] docker-compose.override.yml detectado y aplicado."
  fi
  (cd "$INSTALL_DIR" && $DOCKER_CMD compose --profile linux-mdns -p "$PROJECT_NAME" "${COMPOSE_FILES[@]}" up -d --remove-orphans)
fi

echo "[OK] Actualización completada exitosamente (${NEW_VERSION:-sin versión})."
$DOCKER_CMD ps --filter "name=${PROJECT_NAME}" --format "table {{.Names}}\t{{.Status}}"
