FROM python:3.12-slim

LABEL author="Infinite AI Team" \
    description="Python 3.12 based image crawl4ai, neo4j, and langchain, fastapi, uvicorn for competitor intelligence platform" \
    version="1.0"

# Install build dependencies (g++, gcc, make, etc.)
RUN --mount=type=cache,target=/root/.cache/apt,id=apt,sharing=locked \
    apt-get update && apt-get install -y build-essential \
    && rm -rf /var/lib/apt/lists/*

# NO USE NEXT COMMENTED LINES.  playwright install --with-deps
# ADDRESSES ALL.  NEED TO FIGURE OUT A WAY TO MINIZE THE IMAGE SIZE
# MAY BE INSTALL CHROMIUM ONLY WITH playwright install?
# RUN --mount=type=cache,target=/root/.cache/chromium,sharing=locked \
#     apt-get install -y chromium
# RUN which chromium
# ENV PLAYWRIGHT_BROWSERS_PATH=0
# ENV CHROMIUM_PATH=/usr/bin/chromium

WORKDIR /image
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip,id=pip,sharing=locked \
    pip install \
    --trusted-host pypi.org \
    --trusted-host files.pythonhosted.org \
    --force-reinstall -r requirements.txt

# ensure that chromium and browsers and their dependencies are 
# all installed
# apt-get update is a must it seems! else build breaks
# with 403 forbidden IP addresses
RUN --mount=type=cache,target=/root/.cache/playwright,id=playwright,sharing=locked \
    apt-get update \
    && playwright install chromium --with-deps \
    && rm -rf /var/lib/apt/lists/*

# RUN update-ca-certificates -> NEED TO FIGURE HOW TO MAKE THIS WORK
# THIS ENSURES THAT THE ca-certificates.crt THAT IS USED BY PYTHON
# BY DEFAULT IS ALSO ADDED TO WITH ZSCALER SELF SIGNED AND THUS
# SHOULD WORK FOR ANY SITE WHERE ZSCALER IS CHANGING THE SSL CERT
COPY selfsigned.pem /tmp/selfsigned.pem
COPY chain*.pem /tmp/
RUN ls -1 /tmp/*.pem
WORKDIR /etc/ssl/certs
RUN cp ./ca-certificates.crt ./cacerts.crt && \
    chmod 777 cacerts.crt && \
    ls -ltr cac* && \
    cat /tmp/selfsigned.pem >> ./cacerts.crt && \
    cat /tmp/chain*.pem >> ./cacerts.crt && \
    ls -ltr cac*
# THIS IS THE KEY.  THIS SHOULD NOT BE DONE FOR PRODUCTION USE
ENV SSL_CERT_FILE=/etc/ssl/certs/cacerts.crt

# ADDED ON 30/SEP/2025 SEEMS THE EMBEDDING CREATION RAN INTO 
# PROBLEMS BECAUSE THE CERTIFICATES NEED TO BE IMPORTED INTO CERTIFI'S
# CACERT TOO
WORKDIR /usr/local/lib/python3.12/site-packages/certifi/
RUN cp cacert.pem cacert_.pem
RUN cat /tmp/selfsigned.pem >> ./cacert.pem && \
    cat /tmp/chain*.pem >> ./cacert.pem && \
    ls -1ltr *.pem

CMD ["python", "-V"]