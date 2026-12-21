#!/bin/sh
# Runs inside the Astra Linux 1.8 container (registry.astralinux.ru/astra/ubi18, pinned by digest in the
# Makefile and in CI):
#   1. Python 3.11 from the Astra repository;
#   2. the core on that system Python with nothing else installed: the demo act must stop payment;
#   3. the whole test suite in a virtual environment built from the hash-pinned requirements/dev.lock.
# Behind a TLS-inspecting proxy pass APT_CA and PIP_CERT with the path of its certificate inside the container.
set -eu

apt_opts=""
if [ -n "${APT_CA:-}" ]; then
    apt_opts="-o Acquire::https::CAInfo=$APT_CA"
fi
# shellcheck disable=SC2086  # apt_opts is empty or one option
apt-get -qq $apt_opts update
# shellcheck disable=SC2086
DEBIAN_FRONTEND=noninteractive apt-get -qq $apt_opts install -y --no-install-recommends python3 python3-venv >/dev/null

echo "Astra Linux $(cat /etc/astra_version), $(python3 --version)"

# The checkout is mounted read-only; tests write next to the sources, so they run on a copy.
mkdir -p /tmp/provero
tar -C /src --exclude=.git --exclude=_site --exclude=var --exclude=node_modules -cf - . | tar -C /tmp/provero -xf -
cd /tmp/provero

# The core needs only the standard library: no pip, no packages, the system interpreter as it ships.
code=0
PYTHONPATH=/tmp/provero PROVERO_SIGNING_KEY=demo-key-for-examples-only-not-a-secret python3 -m provero.cli audit \
    --gge examples/moscow_minstroy_rim_301.gge.xml \
    --ks2 examples/ks2_07_overpayment.xml \
    --ks6a examples/ks6a_prior.json \
    --format 1c-json --out /tmp/protocol_1c.json >/dev/null || code=$?
if [ "$code" -ne 2 ]; then
    echo "The demo act should stop payment (exit code 2), got $code" >&2
    exit 1
fi
PYTHONPATH=/tmp/provero python3 -m provero.cli verify-protocol --protocol /tmp/protocol_1c.json >/dev/null
echo "Core on the system Python: the demo act stops payment, the protocol verifies."

python3 -m venv /tmp/venv
/tmp/venv/bin/pip install -q --require-hashes -r requirements/dev.lock -r requirements/build.lock
/tmp/venv/bin/pip install -q --no-deps --no-build-isolation -e .
/tmp/venv/bin/python -m pytest -q -p no:cacheprovider
