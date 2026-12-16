#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ponto de entrada do comando ``zelapac`` e do serviço."""

import sys

sys.dont_write_bytecode = True      # não deixa __pycache__ dentro dos diretórios do pacote

import zelapac  # noqa: E402

if __name__ == "__main__":
    sys.exit(zelapac.main())
