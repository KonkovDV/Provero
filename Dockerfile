# Air-gapped on-premise container for Provero MVK v0.2 (zero external runtime dependencies)
# Pinned by immutable multi-arch SHA-256 manifest digest (python:3.12-slim)
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d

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
