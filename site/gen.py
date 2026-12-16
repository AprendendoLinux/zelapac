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
YUM7 = """sudo curl -fsSL %s/el7/zelapac.repo -o /etc/yum.repos.d/zelapac.repo
sudo yum install zelapac""" % RAW


def page(name, title, description, body):
    html = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<meta name="description" content="%s">
<link rel="icon" href="img/logo.svg" type="image/svg+xml">
<link rel="icon" href="img/favicon-32.png" type="image/png" sizes="32x32">
<link rel="apple-touch-icon" href="img/apple-touch-icon.png">
<meta name="theme-color" content="#0f766e">
<link rel="canonical" href="__ORIGEM__/%(path)s">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Zelapac">
<meta property="og:locale" content="pt_BR">
<meta property="og:title" content="%(title)s">
<meta property="og:description" content="%(desc)s">
<meta property="og:url" content="__ORIGEM__/%(path)s">
<meta property="og:image" content="__ORIGEM__/img/card.jpg?v=%(version)s">
<meta property="og:image:secure_url" content="__ORIGEM__/img/card.jpg?v=%(version)s">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Zelapac: zela pelos pacotes do seu servidor (APT, DNF e YUM)">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="%(title)s">
<meta name="twitter:description" content="%(desc)s">
<meta name="twitter:image" content="__ORIGEM__/img/card.jpg?v=%(version)s">
<meta name="twitter:image:alt" content="Zelapac: zela pelos pacotes do seu servidor (APT, DNF e YUM)">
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
""".replace("%(path)s", "" if name == "index.html" else name).replace("%(title)s", title).replace("%(desc)s", description).replace("%(version)s", VERSION) % (title, description, REPO, body, REPO, VERSION)
    with open(os.path.join(HERE, "public", name), "w", encoding="utf-8") as handle:
        handle.write(html)


def fill(name):
    with open(os.path.join(HERE, "src", name), encoding="utf-8") as handle:
        text = handle.read()
    return text.replace("@APT@", APT).replace("@DNF@", DNF).replace("@YUM7@", YUM7).replace("@REPO@", REPO).replace("@RAW@", RAW).replace("@VERSION@", VERSION)


page("index.html", "Zelapac — zela pelos pacotes do seu servidor",
     "Alertas de atualização na hora e relatório diário ao cliente, para Debian, Ubuntu, RHEL e derivados (inclusive o CentOS 7).", fill("index.html"))
page("manual.html", "Manual do Zelapac", "Instalação, configuração, uso e solução de problemas do Zelapac.", fill("manual.html"))
print("site gerado (versão %s)" % VERSION)
