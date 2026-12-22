#!/bin/bash
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

# Record host pressure and pod restarts before pytest tears down the clusters.
# A worker can still be starting or already gone when we sample its API.
set -u
shopt -s nullglob
while true; do
    date -u
    awk '/^MemAvailable:/ {print}' /proc/meminfo
    df -h /
    awk '/^oom_kill / {print}' /proc/vmstat
    for config in "$HOME/.local/state/cvat-pytest/kube/${RUN_PREFIX}"-*-gw*/config; do
        cluster=$(jq -er .cluster "${config%/*}/state.json" 2>/dev/null) || continue
        echo "$cluster (${config%/*})"
        # Read the node container's cgroup v2 counters before Minikube removes it.
        timeout 3 docker exec "$cluster" grep -H . /sys/fs/cgroup/cpu.max \
            /sys/fs/cgroup/cpu.stat /sys/fs/cgroup/cpu.pressure \
            /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.current 2>/dev/null
        kubectl --kubeconfig="$config" --context="$cluster" --namespace=internal \
            --request-timeout=3s get pods -o json 2>/dev/null |
            jq -r '"\(.items | length) pods", (.items[] | .metadata.name as $pod | .status.containerStatuses[]?
                | select(.restartCount > 0 or .state.terminated.reason == "OOMKilled")
                | [$pod, .name, .restartCount, .lastState.terminated.reason, .state.terminated.reason] | @tsv)'
    done
    vmstat -w -y 15 1
done
