#!/bin/bash
# Two-endpoint lab: the client stays in the default namespace, the simulated
# gateway runs inside a network namespace reached through a veth pair.
# Usage: lab.sh setup|cleanup|status
set -u
VETH_A=veth-obs0
VETH_B=veth-obs1
NS=obs-gw
HOST_IP=10.9.0.1
HOST_IP2=10.9.0.3
GW_IP=10.9.0.2

setup() {
  cleanup
  sudo ip netns add "$NS"
  sudo ip link add "$VETH_A" type veth peer name "$VETH_B"
  sudo ip link set "$VETH_B" netns "$NS"
  sudo ip addr add "$HOST_IP/24" dev "$VETH_A"
  sudo ip addr add "$HOST_IP2/24" dev "$VETH_A"
  sudo ip link set "$VETH_A" up
  sudo ip netns exec "$NS" ip addr add "$GW_IP/24" dev "$VETH_B"
  sudo ip netns exec "$NS" ip link set "$VETH_B" up
  sudo ip netns exec "$NS" ip link set lo up
  echo "lab ready: host $HOST_IP,$HOST_IP2  gateway $GW_IP"
}

cleanup() {
  sudo ip netns del "$NS" 2>/dev/null
  sudo ip link del "$VETH_A" 2>/dev/null
  true
}

status() {
  ip -4 addr show "$VETH_A" 2>/dev/null | grep inet
  sudo ip netns exec "$NS" ip -4 addr show "$VETH_B" 2>/dev/null | grep inet
}

case "${1:-setup}" in
  setup) setup ;;
  cleanup) cleanup ;;
  status) status ;;
  *) echo "usage: $0 setup|cleanup|status" ;;
esac
