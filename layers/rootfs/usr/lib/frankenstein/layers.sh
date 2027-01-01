#!/bin/sh
# Merge the package records of the chosen layers, refresh the library cache.
set -e
for s in /usr/lib/frankenstein/layers/*.status; do
  [ -e "$s" ] && { echo; cat "$s"; } >> /var/lib/dpkg/status
done
ldconfig
