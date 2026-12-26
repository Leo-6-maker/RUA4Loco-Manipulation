#!/usr/bin/env bash
# From a clean worktree. One lock for the entire supervisor + plant + optional worker.
set -euo pipefail
umask 077
if [[ $1 != --inner ]]; then
    : "${RUA_R33_ROOT:?}" "${RUA_R34_ROOT:?}" "${RUA_SIM_ROOT:?}" "${RUA_R35B_OUTPUT_ROOT:?}"
    [[ -d $RUA_R35B_OUTPUT_ROOT && $(realpath "$RUA_R35B_OUTPUT_ROOT") == "$RUA_R35B_OUTPUT_ROOT" ]]
    [[ -z $(git status --porcelain) ]] || { echo "Dirty code" >&2; exit 1; }
    sha256sum --status -c research/r35b/inputs.sha256
    export RUA_EXEC_SHA=$(git rev-parse HEAD) RUA_HOST_NET=$(readlink /proc/self/ns/net)
    mkdir -p "$HOME/.cache/rua"
    if pgrep -x 'testbed.*|rl_sim_mujoco|go2_x5_ocs2_nod|mujoco' >&2; then exit 75; fi
    exec flock -n -E 75 "$HOME/.cache/rua/r35-physics.lock" \
        unshare -Urnimpf --mount-proc bash "$0" --inner "$@"
fi
shift
[[ $(readlink /proc/self/ns/net) != "${RUA_HOST_NET:?}" ]]
mount --make-rprivate /
ip link set lo up
mount -t tmpfs tmpfs /tmp
mount -t tmpfs tmpfs /run
mkdir /tmp/min-dev
for i in null random urandom zero; do
    touch /tmp/min-dev/$i
    mount --bind /dev/$i /tmp/min-dev/$i
done
mount -t tmpfs tmpfs /dev
mkdir /dev/shm
for i in null random urandom zero; do
    touch /dev/$i
    mount --bind /tmp/min-dev/$i /dev/$i
done
for tree in "$PWD" "$RUA_R33_ROOT" "$RUA_R34_ROOT" "$RUA_SIM_ROOT" "$HOME/.cache/rua-r18-v2" "$HOME/.cache/rua-e003-r2"; do
    mount --bind "$tree" "$tree"
    mount -o remount,bind,ro "$tree"
done
unset DISPLAY WAYLAND_DISPLAY ROS_DOMAIN_ID ROS_MASTER_URI ROS_IP ASYNC_REALTIME PYTHONPATH TOKEN CHANNEL
export TMPDIR=/tmp XDG_CACHE_HOME=/tmp/cache PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export ROS_PACKAGE_PATH="$RUA_SIM_ROOT/install/share" AMENT_PREFIX_PATH="$RUA_SIM_ROOT/install"
export RUA_OCS2_TASK_INFO="$HOME/.cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
case "$1" in
    xr_probe) exec .venv/bin/python -m research.r35b.xr_probe ;;
    lift) exec .venv/bin/python -m research.r35b.lift "$RUA_R35B_OUTPUT_ROOT/lift" ;;
    check) exec .venv/bin/python -c 'import os,socket;print(socket.if_nameindex(),os.listdir("/dev"))' ;;
    *) exec .venv/bin/python -m research.r35b.run "$1" ;;
esac
