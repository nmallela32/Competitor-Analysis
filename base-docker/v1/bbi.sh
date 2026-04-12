#!/bin/sh
set +x
# start a subshell
export ROOTDIR=${PWD}
(
set +x
# build the base python 3.10-slim based image & given requirements.txt
# fastapi, fastmcp, langgraph, langchain-ollama, langchain-openai
# sqlalchemy, psycopg2-binary
# and others
cd  ${ROOTDIR}/agenticai
docker build --tag ci/agenticai .
)

