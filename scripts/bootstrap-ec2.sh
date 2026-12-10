#!/usr/bin/env bash
# Run ON the EC2 instance (Ubuntu 24.04) once: installs Docker Engine, Compose v2, git and the AWS CLI.
# Expected: "docker compose version" prints v2.x. Log out and back in so the docker group applies.
set -euo pipefail
sudo apt-get update -y
sudo apt-get install -y docker.io docker-compose-v2 git curl
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
command -v aws >/dev/null || sudo snap install aws-cli --classic
docker --version; docker compose version; aws --version
echo "Done. Log out and SSH in again so you can run docker without sudo."
