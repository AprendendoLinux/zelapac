#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Zelapac legacy: tudo o que é específico do YUM (CentOS 7, RHEL 7, Oracle Linux 7 e derivados).

A consulta ao YUM roda em ``zelapac_yum_collect.py`` com o Python 2 do sistema (a API do YUM não existe em
Python 3); o resto do Zelapac roda no Python 3.6 do EL7.
"""

import glob
import json
import os
import re
import sqlite3
import subprocess

from zelapac import HistoryEntry, PackageResult, Update, log

LABEL = "YUM"
UPGRADE_COMMAND = "sudo yum update"
PYTHON2 = "/usr/bin/python2"
COLLECTOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zelapac_yum_collect.py")
YUM_HISTORY_DIR = "/var/lib/yum/history"
# O que muda quando o YUM baixa metadados novos ou o rpm instala pacotes.
YUM_WATCH = ("/var/cache/yum/*/*/*/repomd.xml", "/var/lib/rpm/Packages")
COLLECT_MARKER = "@@ZELAPAC-JSON@@"
REPO_SETTLE = 20        # segundos sem mexer nesses arquivos até considerar que o YUM terminou
INPROGRESS_GRACE = 6 * 3600     # transação sem fim e mais nova que isso ainda pode estar rodando


KERNEL_RE = re.compile(
    r"^kernel(-(uek|rt|64k|debug|automotive|zfcpdump))*"
    r"(-(core|modules|modules-core|modules-extra|modules-internal))?$"
)


def is_kernel_package(name):
    """True só para o kernel em si (kernel, kernel-uek, kernel-rt...); headers, devel e tools não contam."""
    return bool(KERNEL_RE.match(name))


def collect_updates(update_cache=True, skip_broken=True, timeout=900, load_plugins=True):
    """Retorna a lista de ``Update`` pendentes, ou ``None`` se o YUM falhou (falha não é "tudo em dia")."""
    cmd = [PYTHON2, COLLECTOR]
    if not update_cache:
        cmd.append("--no-refresh")
    if not skip_broken:
        cmd.append("--strict-repos")
    if not load_plugins:
        cmd.append("--no-plugins")
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        log.error("O YUM não respondeu em %d s; ciclo abortado.", timeout)
        return None
    except OSError as exc:
        log.error("Não foi possível executar o coletor do YUM: %s", exc)
        return None

    payload = None
    for line in proc.stdout.splitlines():
        if line.startswith(COLLECT_MARKER):
            try:
                payload = json.loads(line[len(COLLECT_MARKER):])
            except ValueError:
                payload = None
    if proc.returncode != 0 or payload is None:
        detail = (proc.stderr or "").strip().splitlines()
        log.error("Falha ao consultar o YUM (código %s): %s", proc.returncode,
                  " | ".join(detail[-3:]) if detail else "sem detalhes")
        return None
    if payload.get("warning"):
        log.warning("%s", payload["warning"])
    updates = [Update(i["name"], i["installed"], i["candidate"], bool(i["security"])) for i in payload["updates"]]
    updates.sort(key=lambda u: (not u.security, u.name))
    return updates


def parse_needs_restarting(output):
    """Motivos do ``needs-restarting -r``: linhas ``  pacote -> versão`` (EL7) ou ``  * pacote`` (EL8+)."""
    reasons = []
    for line in output.splitlines():
        match = re.match(r"^\s+(?:\*\s+)?(\S+)(?:\s+->.*)?\s*$", line)
        if match:
            reasons.append(match.group(1))
    return sorted(set(reasons))


_reboot_warned = []


def _warn_reboot_unknown(detail):
    """Avisa uma vez só por execução: sem o needs-restarting não dá para saber se o servidor precisa reiniciar."""
    if not _reboot_warned:
        _reboot_warned.append(detail)
        log.warning("Não foi possível saber se o servidor precisa reiniciar (%s). Instale o yum-utils "
                    "(yum install yum-utils).", detail)


def reboot_required():
    """Usa ``needs-restarting -r`` (yum-utils). Retorna ``(precisa, motivos)``."""
    try:
        proc = subprocess.run(["needs-restarting", "-r"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True, timeout=180)
    except subprocess.TimeoutExpired:
        _warn_reboot_unknown("needs-restarting não respondeu em 3 minutos")
        return False, []
    except (OSError, subprocess.SubprocessError):
        _warn_reboot_unknown("needs-restarting não encontrado")
        return False, []
    if proc.returncode == 1:
        return True, parse_needs_restarting(proc.stdout)
    if proc.returncode != 0:
        _warn_reboot_unknown("needs-restarting -r terminou com código %d" % proc.returncode)
    return False, []


def repo_signature(patterns=YUM_WATCH):
    """Quando foram modificados os arquivos que o YUM/rpm mexem ao baixar metadados ou instalar pacotes."""
    items = []
    for pattern in patterns:
        for path in glob.glob(pattern):
            try:
                items.append((path, os.stat(path).st_mtime))
            except OSError:
                pass
    return tuple(sorted(items))


def repo_changed(previous, current, now, settle=REPO_SETTLE):
    """True se o YUM/rpm mexeu nos arquivos e já terminou (evita checar no meio de um 'yum makecache')."""
    if current == previous:
        return False
    newest = max([mtime for _path, mtime in current] or [0.0])
    return now - newest >= settle


def short_name(name):
    return name


def _evr_text(epoch, version, release):
    return "%s%s-%s" % ("%s:" % epoch if epoch not in (0, "0", None, "") else "", version, release)


# Estados do histórico do YUM (trans_data_pkgs.state)
NEW_STATES = ("Update",)                                    # pacote novo de uma atualização
OLD_STATES = ("Updated",)                                   # pacote substituído
INSTALL_STATES = ("Install", "True-Install", "Dep-Install")   # kernel novo é instalado em paralelo


def read_yum_history(directory=YUM_HISTORY_DIR, since_ts=0):
    """Lê as transações do YUM iniciadas desde ``since_ts`` e devolve as que atualizaram pacotes.

    O YUM guarda o histórico em ``history-AAAA-MM-DD.sqlite`` (um arquivo novo a cada ``yum history new``).
    Transações sem linha de comando (yum-cron, PackageKit, que usam a API) são marcadas como automáticas.
    """
    entries = []
    for path in sorted(glob.glob(os.path.join(directory, "history-*.sqlite"))):
        db = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=10)
        try:
            transactions = db.execute(
                "SELECT b.tid, b.timestamp, e.timestamp, b.loginuid, c.cmdline, e.return_code FROM trans_beg b "
                "LEFT JOIN trans_end e ON e.tid = b.tid LEFT JOIN trans_cmdline c ON c.tid = b.tid "
                "WHERE b.timestamp >= ? ORDER BY b.tid", (int(since_ts) - 1,)).fetchall()
            for tid, begin, end, uid, cmdline, code in transactions:
                rows = db.execute(
                    "SELECT d.state, d.done, p.name, p.epoch, p.version, p.release FROM trans_data_pkgs d "
                    "JOIN pkgtups p ON p.pkgtupid = d.pkgtupid WHERE d.tid = ?", (tid,)).fetchall()
                old = {}
                for state, _done, name, epoch, version, release in rows:
                    if state in OLD_STATES:
                        old[name] = _evr_text(epoch, version, release)
                upgrades = []
                for state, done, name, epoch, version, release in rows:
                    if state in NEW_STATES or (state in INSTALL_STATES and is_kernel_package(name)):
                        upgrades.append((name, old.get(name, "-"), _evr_text(epoch, version, release),
                                         str(done).upper() == "TRUE"))
                cmdline = (cmdline or "").strip()
                automatic = cmdline == "" or "yum-cron" in cmdline
                error = "" if end is None or code in (0, None) else "transação com erro (código %s)" % code
                entries.append(HistoryEntry(float(begin), None if end is None else float(end), cmdline,
                                            "" if uid in (None, -1, 4294967295) else str(uid), automatic, error,
                                            upgrades))
        finally:
            db.close()
    return entries


class Backend(object):
    LABEL = LABEL

    def __init__(self, history_dir=YUM_HISTORY_DIR, history_reader=None):
        self.history_dir = history_dir
        self.history_reader = history_reader or (lambda since: read_yum_history(self.history_dir, since))

    def collector(self, cfg):
        def collect(update_cache=True):
            return collect_updates(update_cache, cfg.skip_broken_repos, cfg.collect_timeout, cfg.load_plugins)
        return collect

    def reboot_required(self):
        return reboot_required()

    def signature(self):
        return repo_signature()

    def changed(self, previous, current, now):
        return repo_changed(previous, current, now)

    def record_runs(self, history, now):
        """Lê o histórico do YUM e grava as transações que atualizaram pacotes (insumo do relatório)."""
        try:
            entries = self.history_reader(history.since_ts)
        except Exception as exc:        # histórico ausente ou ilegível: segue sem histórico
            log.debug("Histórico do YUM indisponível: %s", exc)
            return True
        for entry in sorted(entries, key=lambda e: e.start_ts):
            if entry.automatic or not entry.upgrades or entry.start_ts < history.since_ts:
                continue            # yum-cron e afins não são trabalho do administrador
            if history.has_run(entry.start_ts, entry.commandline):
                continue
            running = entry.end_ts is None
            if running and now - entry.start_ts < INPROGRESS_GRACE:
                continue
            results = [PackageResult(n, o, v, bool(ok) and not running and not entry.error)
                       for n, o, v, ok in entry.upgrades]
            if history.add_run(entry, results) is not None:
                log.info("Atualização registrada: %d pacote(s), %d com falha.",
                         len(results), sum(1 for r in results if not r.ok))
        return True
