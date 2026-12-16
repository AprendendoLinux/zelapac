#!/usr/bin/env python3
"""Monta index.html e manual.html (cabeçalho e rodapé comuns). Rode depois de editar: python3 site/gen.py"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = re.search(r'^__version__ = "(.*)"', open(os.path.join(HERE, "..", "src", "zelapac.py"), encoding="utf-8").read(), re.M).group(1)
REPO = "https://github.com/AprendendoLinux/zelapac"
RAW = "https://raw.githubusercontent.com/AprendendoLinux/zelapac/repo"

APT = """sudo curl -fsSL %s/zelapac.gpg -o /usr/share/keyrings/zelapac.gpg
echo "deb [signed-by=/usr/share/keyrings/zelapac.gpg] %s/apt ./" | sudo tee /etc/apt/sources.list.d/zelapac.list
sudo apt update
sudo apt install zelapac""" % (RAW, RAW)
DNF = """sudo curl -fsSL %s/rpm/zelapac.repo -o /etc/yum.repos.d/zelapac.repo
sudo dnf install zelapac""" % RAW


def page(name, title, description, body):
    html = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<meta name="description" content="%s">
<link rel="icon" href="img/logo.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&family=Space+Grotesk:wght@700&family=JetBrains+Mono&display=swap" rel="stylesheet">
<link rel="stylesheet" href="style.css">
</head>
<body>
<header><div class="wrap">
<a class="brand" href="./"><img src="img/logo.svg" alt=""><span>Zela<b>pac</b></span></a>
<nav><a href="./#instalar">Instalar</a><a href="./#emails">E-mails</a><a href="manual.html">Manual</a><a href="%s" target="_blank" rel="noopener noreferrer">GitHub</a></nav>
</div></header>
%s
<footer><div class="wrap">
<p>Código-fonte, pacotes e versões: <a href="%s" target="_blank" rel="noopener noreferrer">github.com/AprendendoLinux/zelapac</a> · Licença GPL-3.0-or-later</p>
<p>Zelapac - Versão %s - Desenvolvido por <a href="https://henrique.tec.br" target="_blank" rel="noopener noreferrer">Henrique Fagundes</a></p>
</div></footer>
<script src="app.js"></script>
</body>
</html>
""" % (title, description, REPO, body, REPO, VERSION)
    with open(os.path.join(HERE, "public", name), "w", encoding="utf-8") as handle:
        handle.write(html)


def fill(name):
    with open(os.path.join(HERE, "src", name), encoding="utf-8") as handle:
        text = handle.read()
    return text.replace("@APT@", APT).replace("@DNF@", DNF).replace("@REPO@", REPO).replace("@RAW@", RAW).replace("@VERSION@", VERSION)


page("index.html", "Zelapac — zela pelos pacotes do seu servidor",
     "Alertas de atualização na hora e relatório diário ao cliente, para Debian, Ubuntu, RHEL e derivados.", fill("index.html"))
page("manual.html", "Manual do Zelapac", "Instalação, configuração, uso e solução de problemas do Zelapac.", fill("manual.html"))
print("site gerado (versão %s)" % VERSION)
