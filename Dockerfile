# On-premise container for Provero MVK: the standard library only, no network at run time.
# Both stages use the same base image, pinned by its multi-arch SHA-256 manifest digest.

# Stage 1 builds the wheel. Its only download is the build backend, pinned by hash in
# requirements/build.lock; --no-build-isolation keeps pip from fetching an unpinned one.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
WORKDIR /src
COPY requirements/build.lock requirements/build.lock
RUN pip install --no-cache-dir --require-hashes -r requirements/build.lock
COPY pyproject.toml README.md LICENSE NOTICE.md ./
COPY provero ./provero
COPY reliability_lab ./reliability_lab
RUN pip wheel --no-cache-dir --no-deps --no-build-isolation --wheel-dir /wheels .

# Stage 2 installs that wheel from the local directory (--no-index: nothing is downloaded).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PROVERO_CONTOUR=ON_PREMISE_AIR_GAPPED

RUN groupadd --system --gid 10001 provero \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin provero

COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-deps --no-index /wheels/*.whl && rm -rf /wheels

WORKDIR /app
COPY examples ./examples
RUN chown -R root:root /app && chmod -R a-w /app

# A numeric user, so that runAsNonRoot can verify it without reading /etc/passwd.
USER 10001:10001

ENTRYPOINT ["python", "-m", "provero.cli"]
CMD ["--help"]
