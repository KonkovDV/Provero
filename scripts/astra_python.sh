#!/bin/sh
# Python 3.11 from the Astra repository, inside the Astra Linux 1.8 container. `make astra-image` runs it once and
# keeps the result in the image that CI caches; astra_check.sh runs it again and finds everything in place.
# Behind a TLS-inspecting proxy pass APT_CA with the path of its certificate inside the container.
set -eu

if python3 -c "import ensurepip, venv" 2>/dev/null; then
    exit 0
fi

apt_opts="-o Acquire::Retries=3 -o Acquire::https::Timeout=30"
if [ -n "${APT_CA:-}" ]; then
    apt_opts="$apt_opts -o Acquire::https::CAInfo=$APT_CA"
fi
# The server of the vendor may be out of reach for a while, and `apt-get update` calls that a warning.
for pause in 30 90 0; do
    # shellcheck disable=SC2086  # apt_opts is a list of options
    if apt-get -qq $apt_opts update &&
        DEBIAN_FRONTEND=noninteractive apt-get -qq $apt_opts install -y --no-install-recommends \
            python3 python3-venv >/dev/null; then
        exit 0
    fi
    sleep "$pause"
done
echo "The Astra repository does not answer: Python 3.11 is not installed" >&2
exit 1
