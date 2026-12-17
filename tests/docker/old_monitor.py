#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Faz o papel do APT Monitor Plus / DNF Monitor Plus nos testes de migração.

Os pacotes antigos foram descartados. O Zelapac nasceu do código deles e grava estado e histórico no mesmo formato:
o núcleo, configurado com os caminhos antigos (/etc/<pacote>/, /var/lib/<pacote>/), gera os dados que a migração
precisa levar. Uso: old_monitor.py -c /etc/apt-monitor-plus/apt-monitor.conf --once | --report
"""

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))

import zelapac  # noqa: E402

zelapac.use_backend(__import__("zelapac_apt" if os.path.exists("/usr/bin/apt-get") else "zelapac_dnf"))
sys.exit(zelapac.main(sys.argv[1:]))
