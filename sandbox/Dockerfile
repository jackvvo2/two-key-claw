FROM nvcr.io/nvidia/base/ubuntu:24.04

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    python3 \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /sandbox/inbox /sandbox/drafts /sandbox/state \
    && chmod 0755 /sandbox /sandbox/inbox /sandbox/drafts /sandbox/state

WORKDIR /sandbox
