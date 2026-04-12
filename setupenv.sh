#!/bin/bash

# this script will install rootless docker, docker compose and docker buildx
# and then pull commonly used docker images used in this project
#
# the expectation is that this script will be run in Ubuntu-24.04 under wsl2 
# with latest update of wsl on a windows machine

# usage: setupenv.sh
# if docker is found in the path, it skips all docker installation related stuff
# and pulls the images
# if the images already exist, it should get over quick else it may pull latest
# images - though the pulls are version tagged
# so repull should be nill

set -x

command_exists () {
  command -v "$1" &> /dev/null
}

if ! command_exists docker; then
    echo "--- Docker command not found. Initiating full Rootless Docker installation. ---"

    sudo apt-get update
    sudo apt-get install -y uidmap iptables

    mkdir -p ~/docker-ce
    cd ~/docker-ce
    curl -fsSL https://get.docker.com/rootless -o dockerrootless.sh
    chmod +x ./dockerrootless.sh
    ./dockerrootless.sh

    echo 'export DOCKER_HOST=unix:///run/user/$(id -u)//docker.sock' >> ~/.bashrc
    echo 'export PATH=$HOME/bin:$PATH' >> ~/.bashrc

    DOCKER_COMPOSE_VERSION=$(curl -s https://api.github.com/repos/docker/compose/releases/latest | grep -Po '"tag_name": "\K.*?(?=")')
    mkdir -p ~/.docker/cli-plugins/
    curl -SL https://github.com/docker/compose/releases/download/${DOCKER_COMPOSE_VERSION}/docker-compose-linux-x86_64 -o ~/.docker/cli-plugins/docker-compose
    chmod +x ~/.docker/cli-plugins/docker-compose
    cp ~/.docker/cli-plugins/docker-compose ~/bin/

    BUILDX_VERSION=$(curl -s https://api.github.com/repos/docker/buildx/releases/latest | grep -Po '"tag_name": "\K.*?(?=")')
    DOWNLOAD_URL="https://github.com/docker/buildx/releases/download/${BUILDX_VERSION}/buildx-${BUILDX_VERSION}.linux-amd64"
    curl -L "${DOWNLOAD_URL}" -o ~/.docker/cli-plugins/docker-buildx
    chmod +x ~/.docker/cli-plugins/docker-buildx

    . ~/.bashrc
    echo "--- Installation routine finished. Docker is now configured. ---"
else
    echo "--- Docker command found. Skipping installation and continuing with pulls. ---"
fi

echo "Executing 'docker pull' for required images."

docker pull mcr.microsoft.com/playwright/python:v1.55.0-noble
docker pull node:20-alpine
docker pull nginx:alpine
docker pull python:3.12-slim
docker pull neo4j:5.19-community
docker pull neo4j:2025.09-community

set +x
