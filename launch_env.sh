#!/usr/bin/env bash

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1

# models get lower priority than ui
# - ui is ~5ms
# - modeld is 20ms
# - DM is 10ms
# in order to run ui at 60fps (16.67ms), we need to allow
# it to preempt the model workloads. we have enough
# headroom for this until ui is moved to the CPU.
export QCOM_PRIORITY=12

if [ -z "$AGNOS_VERSION" ]; then
  export AGNOS_VERSION="19.9"
fi

export STAGING_ROOT="/data/safe_staging"

# self-hosted sunnylink endpoint (suspi/opcloud on daystrom)
export SUNNYLINK_API_HOST="https://op.cashewbucket.dev"
export SUNNYLINK_ATHENA_HOST="wss://op.cashewbucket.dev/ws"
# suspi: opcloud on the home LAN; reachable = upload everything over the LAN (sunnylink/uploader.py)
export SUNNYLINK_LAN_HOST="http://192.168.1.111:1391"
# suspi: phone-hotspot subnets (comma-separated CIDRs); home and hotspot share the SSID TSSEN, so tethering is told by address
export SUNNYLINK_TETHER_SUBNETS="10.113.146.0/24"
