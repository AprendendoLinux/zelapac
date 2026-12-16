<p align="center"><img src="site/public/img/logo.svg" width="120" alt="Zelapac"></p>
<h1 align="center">Zelapac</h1>
<p align="center">Zela pelos pacotes do seu servidor: alerta o administrador na hora e presta contas ao cliente uma vez por dia.<br>
<b><a href="https://zelapac.henrique.tec.br">zelapac.henrique.tec.br</a></b> · <a href="https://zelapac.henrique.tec.br/manual.html">Manual</a></p>

## Instalar

### Debian 11+ e Ubuntu 20.04+

```bash
sudo curl -fsSL https://raw.githubusercontent.com/AprendendoLinux/zelapac/repo/zelapac.gpg -o /usr/share/keyrings/zelapac.gpg
echo "deb [signed-by=/usr/share/keyrings/zelapac.gpg] https://raw.githubusercontent.com/AprendendoLinux/zelapac/repo/apt ./" | sudo tee /etc/apt/sources.list.d/zelapac.list
sudo apt update
sudo apt install zelapac
```

### RHEL, Rocky, AlmaLinux e Oracle Linux 8, 9 e 10

```bash
sudo curl -fsSL https://raw.githubusercontent.com/AprendendoLinux/zelapac/repo/rpm/zelapac.repo -o /etc/yum.repos.d/zelapac.repo
sudo dnf install zelapac
```

### CentOS 7, RHEL 7 e Oracle Linux 7 (legacy)

```bash
sudo curl -fsSL https://raw.githubusercontent.com/AprendendoLinux/zelapac/repo/el7/zelapac.repo -o /etc/yum.repos.d/zelapac.repo
sudo yum install zelapac
```

Depois:

```bash
sudo nano /etc/zelapac/zelapac.conf
sudo zelapac --check-config
sudo zelapac --test-notify
sudo systemctl restart zelapac
```

Exemplo com todos os canais: [docs/exemplo-configuracao.md](docs/exemplo-configuracao.md).

Quem usa o APT Monitor ou o DNF Monitor só precisa instalar o `zelapac`: configuração, estado e histórico são migrados.

## O que tem aqui

| Caminho | Conteúdo |
|---|---|
| `src/zelapac.py` | Núcleo comum |
| `src/zelapac_apt.py`, `src/zelapac_dnf.py`, `src/zelapac_yum.py` | O que é específico de cada gerenciador (`zelapac_yum_collect.py`: consulta ao YUM em Python 2, no EL7) |
| `packaging/` | `.deb`, `.rpm`, `.el7.rpm` (legacy) e a migração |
| `tests/` | Unitários (`apt`, `dnf` e `yum`), integração em contêiner, systemd e capturas dos e-mails |
| `tools/publish.sh` | Assina e publica os repositórios |
| `site/` | Site e manual |
| branch [`repo`](https://github.com/AprendendoLinux/zelapac/tree/repo) | Repositórios APT e DNF assinados (gerada, não editar) |

## Desenvolver

```bash
python3 -m unittest discover -s tests/apt
python3 -m unittest discover -s tests/dnf
./build.sh                       # dist/*.deb e dist/*.rpm
tests/docker/run-matrix.sh       # instalação e migração em 10 distribuições
tests/docker/systemd-test.sh     # serviço sob systemd real
```

## Publicar uma versão

1. Atualize `__version__` em `src/zelapac.py` e o `CHANGELOG.md`; rode `python3 site/gen.py`.
2. PR, merge e tag `vX.Y.Z` (o workflow cria a release com os pacotes).
3. `tools/publish.sh`, na máquina que guarda a chave de assinatura (`~/zelapac-gpg`, **fora do repositório**).

## Licença

GPL-3.0-or-later. Desenvolvido por [Henrique Fagundes](https://henrique.tec.br).
