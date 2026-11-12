# Reuse the already verified owned image; install into a new immutable UAP image only.
FROM yitong-uap-curated-tools:20261106-v1
USER root
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libreoffice-calc && rm -rf /var/lib/apt/lists/*
RUN /opt/curated-python/bin/pip install --no-cache-dir --index-url https://mirrors.cloud.tencent.com/pypi/simple frictionless==5.18.1 openpyxl==3.1.5
LABEL io.yitong.owner="universal-agent-platform" io.yitong.purpose="incremental-tabular-and-accessibility-tools" io.yitong.version="20261106.2"
