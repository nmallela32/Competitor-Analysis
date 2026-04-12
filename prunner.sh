#!/bin/bash

set +x

AVAILABLE_OPTIONS="bbi, bbix, dbup, scrapperup, scrapperxup, appup"
if [ $# -eq 0 ]; then
    echo "Error: No command provided. "
    echo "runner.sh <command> [proj-name] [compose-yaml-file]"
    echo "Available commands: ${AVAILABLE_OPTIONS}"
    echo "proj-name is required for commands up, dbup, scrapperup, scrapperxup, appup"
    echo "compose-yaml-file is required for commands up and down mandatory"
    echo "  bbi - creates the base docker image ci/agenticai"
    echo "  bbix - creates the base docker image ci/agenticaixvfb"
    echo "  dbup - starts neo4j database server, default uses docker-compose-db.yml"
    echo "  scrapperup - starts the scrapper service, default uses docker-compose-scrapper.yml"
    echo "  scrapperxup - starts the scrapper service but within xvfb, default uses docker-compose-scrapperx.yml"
    echo "  appup - starts the backend api service, default uses docker-compose-app.yml"
    echo "proj-name is the docker compose project name to isolate multiple instances of solution running on the same host"
    echo "  ensure that proj-name is consistent between dbup, scrapperup and appup commands"
    exit 1
fi


COMMAND=${1}
shift

case "$COMMAND" in
    dbup)
        PROJECT_NAME=${1}
        if [[ -z "${PROJECT_NAME}" ]]; then
            echo "Error: proj-name is required for dbup command"
            exit 1
        fi
        docker-compose -f docker-compose-db.yml -p ${PROJECT_NAME} up --build --abort-on-container-failure
        ;;
    scrapperup)
        PROJECT_NAME=${1}
        if [[ -z "${PROJECT_NAME}" ]]; then
            echo "Error: proj-name is required for scrapperup command"
            exit 1
        fi
        docker-compose -f docker-compose-scrapper.yml -p ${PROJECT_NAME} up --build --abort-on-container-failure
        ;;
    scrapperxup)
        PROJECT_NAME=${1}
        if [[ -z "${PROJECT_NAME}" ]]; then
            echo "Error: proj-name is required for scrapperup command"
            exit 1
        fi
        docker-compose -f docker-compose-scrapperx.yml -p ${PROJECT_NAME} up --build --abort-on-container-failure
        ;;
    appup)
        PROJECT_NAME=${1}
        if [[ -z "${PROJECT_NAME}" ]]; then
            echo "Error: proj-name is required for appup command"
            exit 1
        fi
        docker-compose -f docker-compose-app.yml -p ${PROJECT_NAME} up --build --abort-on-container-failure
        ;;
    bbi)
        cd base-docker/v1 && ./bbi.sh
        ;;
    bbix)
        cd base-docker/v1 && ./bbixvfb.sh
        ;;
    *)
        echo "unrecognized command ${COMMAND}. Available options: ${AVAILABLE_OPTIONS}"
        exit 1
        ;;
esac
