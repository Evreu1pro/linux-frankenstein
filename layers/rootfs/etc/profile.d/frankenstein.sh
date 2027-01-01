# Show in plain words what started, on the first screen only.
if [ "$(tty)" = /dev/tty1 ]; then
  for _ in $(seq 1 60); do [ -e /run/frankenstein/summary ] && break; sleep 1; done
  clear; cat /run/frankenstein/summary 2>/dev/null
fi
