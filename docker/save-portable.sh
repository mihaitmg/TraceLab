#!/usr/bin/env bash
# Package a built TraceLab image with its compose file and seccomp profile into one
# archive that runs offline on any Docker host of the same CPU architecture.
#
#   usage: docker/save-portable.sh IMAGE ARCHIVE
#   e.g.   docker/save-portable.sh tracelab:latest dist/tracelab-portable.tar.gz
#
# `make docker-save` builds the image first (DOCKER_PLATFORM=linux/arm64 for Apple
# Silicon or other arm64 hosts) and then calls this script.
set -euo pipefail

usage="usage: $0 IMAGE ARCHIVE"
image="${1:?${usage}}"
archive="${2:?${usage}}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

platform="$(docker image inspect --format '{{.Os}}/{{.Architecture}}{{with .Variant}}/{{.}}{{end}}' "${image}")"
created="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

stage="$(mktemp -d)"
trap 'rm -rf "${stage}"' EXIT
bundle="${stage}/tracelab-portable"
mkdir -p "${bundle}/seccomp"

echo "saving ${image} (${platform})"
docker save --output "${bundle}/tracelab-image.tar" "${image}"
cp "${here}/compose.yaml" "${bundle}/compose.yaml"
cp "${here}/seccomp/tracelab.json" "${bundle}/seccomp/tracelab.json"

# Compose reads .env from the project directory on every OS; the shell environment
# still overrides it (TRACELAB_PORT=18080 docker compose up -d --wait).
cat > "${bundle}/.env" <<EOF
TRACELAB_IMAGE=${image}
TRACELAB_PORT=8080
TRACELAB_CPUS=2
TRACELAB_MEMORY=2g
TRACELAB_MAX_CONCURRENT_SESSIONS=4
EOF

cat > "${bundle}/README.txt" <<EOF
TraceLab portable bundle
========================

Image:     ${image}
Platform:  ${platform}
Created:   ${created}

Requirements: Docker with the Compose plugin on a ${platform} host: Linux, macOS
(Docker Desktop) or Windows (Docker Desktop with the WSL2 backend). No network access
is needed. The image must match the host CPU: under emulation (an amd64 image on Apple
Silicon, or the reverse) GDB cannot trace and the container refuses to start.

Run (bash, zsh or PowerShell; Windows 10 and later ship tar):

  tar -xzf $(basename "${archive}")
  cd tracelab-portable
  docker load -i tracelab-image.tar
  docker compose up -d --wait

Then open http://localhost:8080 and stop it with: docker compose down

Settings live in .env (the shell environment overrides them):
  TRACELAB_PORT     host port, bound to 127.0.0.1 only (default 8080)
  TRACELAB_CPUS     CPU cap (default 2; lower it on a small Docker Desktop VM)
  TRACELAB_MEMORY   memory cap (default 2g)
  TRACELAB_MAX_CONCURRENT_SESSIONS
                    traces, audits and profiles at once (default 4; lower it
                    on a small host)

compose.yaml applies the sandbox: non-root user, read-only root filesystem, no
capabilities, no-new-privileges, seccomp/tracelab.json, pids, memory and CPU limits,
and an exec-enabled tmpfs workspace. Keep seccomp/ next to compose.yaml.
EOF

mkdir -p "$(dirname "${archive}")"
tar -C "${stage}" -czf "${archive}" tracelab-portable
echo "wrote ${archive} ($(du -h "${archive}" | cut -f1), ${platform})"
