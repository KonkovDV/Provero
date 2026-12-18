# Air-gapped on-premise container for Provero MVK v0.2 (zero external runtime dependencies)
# Pinned by immutable multi-arch SHA-256 manifest digest (python:3.12-slim)
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PROVERO_CONTOUR=ON_PREMISE_AIR_GAPPED

RUN groupadd -r provero && useradd -r -g provero -u 10001 provero

WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE.md ./
COPY provero ./provero
COPY reliability_lab ./reliability_lab
COPY examples ./examples

# Install non-editable into site-packages and keep /app read-only for the runtime user
RUN pip install --no-cache-dir --no-deps . \
    && chown -R root:root /app \
    && chmod -R a-w /app

USER provero

ENTRYPOINT ["python", "-m", "provero.cli"]
CMD ["--help"]
