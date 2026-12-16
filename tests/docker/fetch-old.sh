#!/bin/bash
# Baixa as versões antigas publicadas, para testar a migração.
set -euo pipefail
mkdir -p "$(dirname "$0")/old" && cd "$(dirname "$0")/old"
for u in apt-monitor-daemon/releases/download/plus-v1.0.1/apt-monitor-plus_1.0.1-1_all.deb \
         apt-monitor-daemon/releases/download/v1.1.1/apt-monitor_1.1.1-1_all.deb \
         dnf-monitor/releases/download/plus-v1.0.0/dnf-monitor-plus-1.0.0-1.noarch.rpm \
         dnf-monitor/releases/download/v1.1.1/dnf-monitor-1.1.1-1.noarch.rpm; do
    [ -f "${u##*/}" ] || curl -sSfL -O "https://github.com/AprendendoLinux/$u"
done
