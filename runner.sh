#!/bin/bash

set +x

if [ $# -eq 0 ]; then
    echo "Error: No command provided. "
    echo "runner.sh <command> [compose-yaml-file]"
    echo "Available commands: bbi, bbix, up, down"
    echo "for up and down, provide a docker-compose yaml if it is not the"
    echo "default"
    exit 1
fi

COMPOSE_YAML_FILE=${2:-"docker-compose.yml"}

case "$1" in
    bbi)
        cd base-docker/v1 && ./bbi.sh
        ;;
    bbix)
        cd base-docker/v1 && ./bbixvfb.sh
        ;;
    up)
        docker-compose -f ${COMPOSE_YAML_FILE} -p ci up --build --abort-on-container-failure
        ;;
    down)
        docker-compose -f ${COMPOSE_YAML_FILE} -p ci down
        ;;
    *)
        echo "unrecognized ${1}. Available options: bbi, bbix, up, down"
        exit 1
        ;;
esac
