######################################################################
# Copyright (c) 2025 Infinite. All rights reserved.
#######################################################################

FROM dataroamer/genticai
ENV APP_DIRECTORY=/app
WORKDIR ${APP_DIRECTORY}

COPY api/src ${APP_DIRECTORY}
COPY core/src ${APP_DIRECTORY}
COPY core-data/src ${APP_DIRECTORY}
COPY .env ${APP_DIRECTORY}

EXPOSE 8080
EXPOSE 8880
ENV PYTHONPATH=${APP_DIRECTORY}:$PYTHONPATH
ENV LOGLEVEL=INFO
