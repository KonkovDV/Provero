FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PROVERO_CONTOUR=ON_PREMISE_AIR_GAPPED

RUN groupadd -r provero && useradd -r -g provero -u 10001 provero

WORKDIR /app
COPY pyproject.toml ./
COPY provero ./provero
COPY reliability_lab ./reliability_lab
COPY examples ./examples

RUN pip install --no-cache-dir --no-deps -e . && chown -R provero:provero /app

USER provero

ENTRYPOINT ["python", "-m", "provero.cli"]
CMD ["--help"]
