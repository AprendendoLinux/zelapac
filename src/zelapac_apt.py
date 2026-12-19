# SPDX-License-Identifier: GPL-3.0-or-later
"""Zelapac: tudo o que é específico do APT/dpkg (Debian, Ubuntu e derivados)."""

import gzip
import os
import re
import subprocess
import time

from zelapac import HistoryEntry, PackageResult, Update, log, short_name

LABEL = "APT"
UPGRADE_COMMAND = "sudo apt update && sudo apt upgrade"
HISTORY_LOG = "/var/log/apt/history.log"
DPKG_LOG = "/var/log/dpkg.log"
REBOOT_FILE = "/var/run/reboot-required"
DPKG_INFO = "/var/lib/dpkg/info"
DPKG_STATUS = "/var/lib/dpkg/status"
CLOCK_BOOTTIME = getattr(time, "CLOCK_BOOTTIME", 7)      # a constante só existe no Python 3.7+
# Os mesmos pacotes do "needs-restarting -r" do RHEL: atualizados depois do boot, só reiniciando o servidor.
# O kernel (linux-image-*, metapacotes) entra pela KERNEL_RE.
REBOOT_PACKAGES = frozenset(("libc6", "systemd", "dbus", "dbus-daemon", "dbus-broker",
                             "intel-microcode", "amd64-microcode"))
APT_WATCH = ("/var/lib/apt/lists", "/var/lib/dpkg/status")   # mudam quando há lista nova / pacote instalado
APT_SETTLE = 20         # segundos sem mexer nesses caminhos até considerar que o apt terminou
INPROGRESS_GRACE = 300  # segundos: entrada do apt sem End-Date mais nova que isso ainda pode estar rodando


KERNEL_RE = re.compile(
    r"^(?!.*(headers|dbg|tools))("
    r"linux-(signed-)?image-.+"
    r"|linux-(generic|virtual|lowlatency|aws|azure|gcp|oracle|kvm|raspi|ibm|gke|oem)"
    r"(-[a-z]+)?(-[0-9][0-9.]*)?"
    r"|raspberrypi-kernel"
    r")$"
)


def is_kernel_package(name):
    """True só para imagens de kernel e metapacotes (não headers/firmware)."""
    return bool(KERNEL_RE.match(name))


def _is_security_origin(candidate):
    try:
        for origin in candidate.origins:
            archive = (origin.archive or "").lower()
            label = (origin.label or "").lower()
            if archive.endswith("-security") or label == "debian-security":
                return True
    except Exception:
        pass
    return False


def collect_updates(update_cache=True):
    """Retorna a lista de ``Update`` pendentes, ou ``None`` se o apt falhou.

    Distinguir "falha" de "nenhuma atualização" evita falsos "tudo em dia".
    """
    try:
        import apt
        import apt_pkg
    except ImportError:
        log.error("Módulo python3-apt não encontrado (apt install python3-apt).")
        return None

    try:
        cache = apt.Cache()
    except Exception as exc:
        log.error("Falha ao abrir o cache do APT: %s", exc)
        return None

    if update_cache:
        if os.geteuid() != 0:
            log.warning("Sem privilégios de root: 'apt update' ignorado, usando a lista local.")
        else:
            try:
                cache.update()
            except Exception as exc:
                # Lock ocupado (unattended-upgrades) ou repositório fora do ar:
                # seguimos com a lista local, que continua válida.
                log.warning("Não foi possível atualizar as listas do APT (%s); usando a lista local.", exc)
    try:
        cache.open(None)
    except Exception as exc:
        log.error("Falha ao ler o cache do APT: %s", exc)
        return None

    updates = []
    for pkg in cache:
        try:
            if not pkg.is_upgradable or pkg.candidate is None or pkg.installed is None:
                continue
            if pkg._pkg.selected_state == apt_pkg.SELSTATE_HOLD:
                continue  # pacote em 'hold': o admin pediu para não atualizar
            updates.append(Update(pkg.name, pkg.installed.version, pkg.candidate.version,
                                  _is_security_origin(pkg.candidate)))
        except Exception as exc:
            log.debug("Ignorando %s: %s", getattr(pkg, "name", "?"), exc)
    updates.sort(key=lambda u: (not u.security, u.name))
    return updates


def boot_time(proc="/proc", now=None, uptime=None):
    """Quando o sistema subiu: o início do PID 1, pelo campo ``starttime`` de ``/proc/1/stat``.

    Não serve a data de ``/proc/1``: o systemd monta um ``/proc`` próprio para o serviço (ProtectKernelTunables e
    afins), e ali ela é a de quando o *serviço* subiu. O ``starttime`` é contado desde o boot do kernel, como o
    CLOCK_BOOTTIME; a diferença é a idade do PID 1, que vale também num contêiner ou LXC, onde o kernel é o do
    hospedeiro. Sem ele, vale o ``btime`` do kernel.
    """
    try:
        with open(os.path.join(proc, "1", "stat"), encoding="utf-8", errors="replace") as handle:
            # "1 (nome) S ...": o nome pode ter espaços e parênteses; starttime é o 22º campo (20º depois do nome).
            ticks = int(handle.read().rpartition(")")[2].split()[19])
        if uptime is None:
            uptime = time.clock_gettime(CLOCK_BOOTTIME)
        return (time.time() if now is None else now) - (uptime - ticks / float(os.sysconf("SC_CLK_TCK")))
    except (OSError, ValueError, IndexError):
        pass
    try:
        with open(os.path.join(proc, "stat"), encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("btime "):
                    return float(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def removed_packages(names, status=DPKG_STATUS):
    """Dos pacotes em ``names``, os que o dpkg tem como removidos (só sobrou a configuração).

    Remover um pacote também regrava o ``.list`` dele: sem isto, um ``autoremove`` de kernel antigo pareceria
    kernel novo. Um pacote com mais de uma arquitetura só conta como removido se nenhuma estiver instalada.
    """
    states = {}
    try:
        with open(status, encoding="utf-8", errors="replace") as handle:
            name = None
            for line in handle:
                if line.startswith("Package: "):
                    name = line[9:].strip()
                elif line.startswith("Status: ") and name in names:
                    states.setdefault(name, set()).add(line.split()[-1])
    except OSError:
        return set()
    return {name for name, found in states.items() if found <= {"config-files", "not-installed"}}


def needs_reboot_package(name):
    return name in REBOOT_PACKAGES or is_kernel_package(name)


def updated_since(boot, info_dir=DPKG_INFO, status=DPKG_STATUS):
    """Pacotes críticos instalados ou atualizados depois do boot.

    O dpkg regrava ``/var/lib/dpkg/info/<pacote>[:arq].list`` toda vez que instala o pacote (atualização ou
    reinstalação) e não mexe nele quando instala outros: a data do arquivo é a da última instalação. Os removidos
    ficam de fora (ver :func:`removed_packages`).
    """
    names = set()
    try:
        entries = os.listdir(info_dir)
    except OSError:
        return []
    for entry in entries:
        if not entry.endswith(".list"):
            continue
        name = entry[:-5].split(":", 1)[0]
        if not needs_reboot_package(name):
            continue
        try:
            if os.stat(os.path.join(info_dir, entry)).st_mtime > boot:
                names.add(name)
        except OSError:
            pass
    return sorted(names - removed_packages(names, status)) if names else []


def reboot_required(path=REBOOT_FILE, info_dir=DPKG_INFO, proc="/proc", status=DPKG_STATUS):
    """``(precisa, pacotes)``: o ``/var/run/reboot-required`` (Ubuntu, unattended-upgrades, dbus) ou um pacote crítico
    atualizado depois do boot (o Debian não cria aquele arquivo para o kernel, a libc6 e o systemd)."""
    needed, pkgs = False, set()
    if os.path.exists(path):
        needed = True
        try:
            with open(path + ".pkgs", encoding="utf-8", errors="replace") as handle:
                pkgs.update(line.strip() for line in handle if line.strip())
        except OSError:
            pass
    boot = boot_time(proc)
    if boot is not None:
        recent = updated_since(boot, info_dir, status)
        if recent:
            needed = True
            pkgs.update(recent)
    return needed, sorted(pkgs)


UPGRADE_RE = re.compile(r"(\S+) \(([^,()]+), ([^,()]+)(?:, [^()]*)?\)")
DPKG_INSTALLED_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) status installed (\S+) (\S+)\s*$")


def apt_signature(paths=APT_WATCH):
    """Quando foram modificados os caminhos que o apt mexe ao baixar listas ou instalar pacotes."""
    mtimes = []
    for path in paths:
        try:
            mtimes.append(os.stat(path).st_mtime)
        except OSError:
            mtimes.append(0.0)
    return tuple(mtimes)


def apt_changed(previous, current, now, settle=APT_SETTLE):
    """True se o apt mexeu nos arquivos e já terminou (evita checar no meio de um 'apt update')."""
    return current != previous and now - max(current) >= settle



def _parse_apt_date(value):
    parts = value.split()
    if len(parts) != 2:
        return None
    try:
        return time.mktime(time.strptime(" ".join(parts), "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


def parse_history(text):
    """Lê o conteúdo de um history.log do apt e devolve só as execuções que atualizaram pacotes."""
    entries = []
    for block in re.split(r"\n\s*\n", text or ""):
        fields = {}
        for line in block.splitlines():
            key, sep, value = line.partition(": ")
            if sep:
                fields[key.strip()] = value.strip()
        start = _parse_apt_date(fields.get("Start-Date", ""))
        upgrades = [(m.group(1), m.group(2).strip(), m.group(3).strip())
                    for m in UPGRADE_RE.finditer(fields.get("Upgrade", ""))]
        if start is None or not upgrades:
            continue
        commandline = fields.get("Commandline", "")
        requested_by = fields.get("Requested-By", "")
        # unattended-upgrades não é "trabalho do administrador": fica fora dos relatórios.
        automatic = "unattended-upgrade" in commandline
        entries.append(HistoryEntry(start, _parse_apt_date(fields.get("End-Date", "")), commandline,
                                    requested_by, automatic, fields.get("Error", ""), upgrades))
    return entries


def _read_text(path):
    """Lê um log (texto ou .gz); devolve '' se não existir ou não puder ser lido."""
    try:
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except (OSError, EOFError):
        return ""


class Verifier(object):
    """Diz se um pacote chegou à versão nova: dpkg.log primeiro, dpkg-query como reserva.

    Atenção à arquitetura: para pacotes ``Architecture: all`` o apt escreve ``pacote:amd64`` no history.log, mas o
    dpkg escreve ``pacote:all`` no dpkg.log (e o dpkg-query nem acha ``pacote:amd64``). Por isso a busca tenta o nome
    exato e depois ignora a arquitetura.
    """

    def __init__(self, dpkg_logs=(DPKG_LOG + ".1", DPKG_LOG)):
        self.installed = {}         # (pacote:arq, versão) -> instante
        self.any_arch = {}          # (pacote, versão) -> instante, sem a arquitetura
        for path in dpkg_logs:
            for line in _read_text(path).splitlines():
                match = DPKG_INSTALLED_RE.match(line)
                if match:
                    ts = _parse_apt_date(match.group(1))
                    if ts is not None:
                        name, version = match.group(2), match.group(3)
                        self.installed[(name, version)] = ts
                        self.any_arch[(short_name(name), version)] = ts

    def __call__(self, name, new_version, start_ts):
        ts = self.installed.get((name, new_version))
        if ts is None:
            ts = self.any_arch.get((short_name(name), new_version))
        if ts is not None and ts >= start_ts - 5:
            return True
        return self._query(name, new_version)

    @staticmethod
    def _query(name, new_version):
        """Confere no dpkg-query se o pacote está instalado na versão esperada (ou mais nova)."""
        for candidate in (name, short_name(name)):
            try:
                out = subprocess.check_output(["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}\n", candidate],
                                              universal_newlines=True, stderr=subprocess.DEVNULL, timeout=15)
            except (OSError, subprocess.SubprocessError):
                continue            # ex.: "pacote:amd64" não existe para pacotes 'all'; tenta o nome sem arquitetura
            for line in out.splitlines():
                status, _, version = line.strip().partition(" ")
                if status != "installed" or not version:
                    continue
                try:
                    if subprocess.call(["dpkg", "--compare-versions", version, "ge", new_version],
                                       stderr=subprocess.DEVNULL, timeout=15) == 0:
                        return True
                except (OSError, subprocess.SubprocessError):
                    pass
        return False


class Backend(object):
    LABEL = LABEL

    def __init__(self, history_log=HISTORY_LOG, verifier_factory=Verifier):
        self.history_log = history_log
        self.verifier_factory = verifier_factory
        self._history_mtime = None
        self._history_deferred = False

    def collector(self, _cfg):
        return collect_updates

    def reboot_required(self):
        return reboot_required()

    def signature(self):
        return apt_signature()

    def changed(self, previous, current, now):
        return apt_changed(previous, current, now)

    def record_runs(self, history, now):
        """Lê o history.log do apt e grava as execuções que atualizaram pacotes (insumo do relatório)."""
        try:
            mtime = os.stat(self.history_log).st_mtime
        except OSError:
            mtime = None
        if mtime != self._history_mtime or self._history_deferred:
            self._history_deferred = False
            # O apt gira o history.log em .1.gz (compress, sem delaycompress); aceita também .1 puro.
            text = "\n\n".join(_read_text(self.history_log + suffix) for suffix in (".1.gz", ".1", ""))
            verifier = None
            for entry in sorted(parse_history(text), key=lambda e: e.start_ts):
                if entry.automatic or entry.start_ts < history.since_ts:
                    continue
                if history.has_run(entry.start_ts, entry.commandline):
                    continue
                if entry.end_ts is None and mtime is not None and now - mtime < INPROGRESS_GRACE:
                    self._history_deferred = True   # o apt ainda pode estar trabalhando
                    continue
                verifier = verifier or self.verifier_factory()
                results = [PackageResult(n, o, v, bool(verifier(n, v, entry.start_ts))) for n, o, v in entry.upgrades]
                if history.add_run(entry, results) is not None:
                    log.info("Atualização registrada: %d pacote(s), %d com falha.",
                             len(results), sum(1 for r in results if not r.ok))
            self._history_mtime = mtime

        return True
