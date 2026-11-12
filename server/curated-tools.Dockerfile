# Reuse the platform's already cached browser image. This image installs tools only;
# no existing host package, business container or Docker daemon setting is changed.
FROM yitong-uap-resource-base:20261106
USER root
RUN sed -i 's|http://azure.archive.ubuntu.com/ubuntu|https://mirrors.cloud.tencent.com/ubuntu|g;s|http://security.ubuntu.com/ubuntu|https://mirrors.cloud.tencent.com/ubuntu|g' /etc/apt/sources.list.d/ubuntu.sources && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libreoffice-impress fonts-noto-cjk poppler-utils python3-venv python3-pip && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/curated-python && /opt/curated-python/bin/pip install --no-cache-dir --index-url https://mirrors.cloud.tencent.com/pypi/simple python-pptx==1.0.2 reportlab==4.4.4 pypdfium2==4.30.0 PyYAML==6.0.2 lxml==6.0.2 Pillow==11.3.0 XlsxWriter==3.2.9 pypdf==6.1.3
ENV PATH="/opt/curated-python/bin:/toolchain/bin:/usr/bin:/bin" HOME=/tmp
LABEL io.yitong.owner="universal-agent-platform" io.yitong.purpose="controlled-document-and-template-tools" io.yitong.version="20261106.1"
