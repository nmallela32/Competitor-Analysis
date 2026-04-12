FROM mcr.microsoft.com/playwright/python:v1.55.0-noble

# this base gives both xvfb and playwright components
# need to install only playwright and other requirements
# including any build essentials

# Install build dependencies (g++, gcc, make, etc.)
RUN --mount=type=cache,target=/root/.cache/apt,id=apt,sharing=locked \
    apt-get update && apt-get install -y build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /image
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip,id=pip,sharing=locked \
    pip install \
    --trusted-host pypi.org \
    --trusted-host files.pythonhosted.org \
    --force-reinstall -r requirements.txt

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
WORKDIR /usr/local/lib/python3.12/dist-packages/certifi/
RUN cp cacert.pem cacert_.pem
RUN cat /tmp/selfsigned.pem >> ./cacert.pem && \
    cat /tmp/chain*.pem >> ./cacert.pem && \
    ls -1ltr *.pem
