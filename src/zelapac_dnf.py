#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Zelapac: tudo o que é específico do DNF (RHEL, Rocky, AlmaLinux, Oracle Linux, CentOS Stream).

Executado diretamente (``--collect-json``), é o processo filho que consulta o DNF.
"""

import glob
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys

from zelapac import HistoryEntry, PackageResult, Update, log

LABEL = "DNF"
UPGRADE_COMMAND = "sudo dnf upgrade --refresh"
DNF_HISTORY_DB = "/var/lib/dnf/history.sqlite"
# O que muda quando o DNF baixa metadados novos ou o rpm instala pacotes (sem os arquivos -shm, que mudam até em leituras).
DNF_WATCH = ("/var/cache/dnf/*/repodata/repomd.xml", "/var/lib/rpm/Packages", "/var/lib/rpm/rpmdb.sqlite",
             "/var/lib/rpm/rpmdb.sqlite-wal")
COLLECT_MARKER = "@@ZELAPAC-JSON@@"
REPO_SETTLE = 20        # segundos sem mexer nesses arquivos até considerar que o DNF terminou
INPROGRESS_GRACE = 6 * 3600     # segundos: transação do DNF sem fim e mais nova que isso ainda pode estar rodando


KERNEL_RE = re.compile(
    r"^kernel(-(uek|rt|64k|debug|automotive|zfcpdump))*"
    r"(-(core|modules|modules-core|modules-extra|modules-internal))?$"
)


def is_kernel_package(name):
    """True só para o kernel em si (kernel, kernel-core, kernel-modules*, kernel-uek*, kernel-rt*...).

    ``kernel-headers``, ``kernel-devel``, ``kernel-tools`` e afins não contam.
    """
    return bool(KERNEL_RE.match(name))


def _evr(pkg):
    return str(pkg.evr)


def _collect_in_process(update_cache=True, skip_broken=True, load_plugins=True):
    """Roda o solver do DNF e devolve ``(lista_de_dicts, aviso_ou_None)``.

    Executado em um processo filho (ver ``collect_updates``): a libdnf acumula
    memória e o DNF pode travar em mirrors lentos; assim o daemon fica isolado.
    """
    import dnf

    base = dnf.Base()
    try:
        base.conf.read()
        plugins = False
        if load_plugins:
            # A API não carrega plugins sozinha; sem isso o "versionlock" (e afins) seriam ignorados
            # e pacotes travados gerariam alertas para sempre.
            try:
                base.init_plugins()
                base.pre_configure_plugins()
                plugins = True
            except Exception as exc:
                sys.stderr.write("aviso: plugins do DNF não carregados (%s)\n" % exc)
        # Como o "dnf upgrade --nobest --skip-broken": um pacote com dependência quebrada
        # (ou retido por exclude/versionlock) não impede os demais e não conta como pendente.
        base.conf.best = False
        base.conf.strict = False
        if update_cache:
            base.conf.metadata_expire = 0     # equivalente a "dnf makecache --refresh"
        else:
            base.conf.cacheonly = True
        base.read_all_repos()
        if plugins:
            base.configure_plugins()
        if skip_broken:
            for repo in base.repos.iter_enabled():
                repo.skip_if_unavailable = True   # um repositório fora do ar não cega o monitor
        base.fill_sack()

        installed = {}
        for pkg in base.sack.query().installed():
            current = installed.get(pkg.name)
            if current is None or pkg.evr_cmp(current) > 0:
                installed[pkg.name] = pkg

        security = set()
        try:
            security = set(p.name for p in base.sack.query().upgrades().filter(advisory_type="security"))
        except Exception:
            pass    # sem updateinfo: segue sem marcar segurança

        warning = None
        chosen = []
        try:
            base.upgrade_all()
            base.resolve()
            transaction = base.transaction
            if transaction:
                chosen = list(transaction.install_set)
        except Exception as exc:
            # Falha do solver (dependências quebradas etc.): cai para a lista simples de upgrades.
            warning = "solver do DNF falhou (%s); usando a lista simples de upgrades" % exc
            base.reset(goal=True)
            chosen = list(base.sack.query().upgrades().latest())

        result = {}
        for pkg in chosen:
            current = result.get(pkg.name)
            if current is not None and pkg.evr_cmp(current) <= 0:
                continue
            result[pkg.name] = pkg
        items = []
        for name, pkg in result.items():
            old = installed.get(name)
            items.append({"name": name, "installed": _evr(old) if old is not None else "-",
                          "candidate": _evr(pkg), "security": name in security})
        return items, warning
    finally:
        base.close()


def collect_updates(update_cache=True, skip_broken=True, timeout=900, load_plugins=True):
    """Retorna a lista de ``Update`` pendentes, ou ``None`` se o DNF falhou.

    Distinguir "falha" de "nenhuma atualização" evita falsos "tudo em dia".
    """
    cmd = [sys.executable, os.path.abspath(__file__), "--collect-json"]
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
        log.error("O DNF não respondeu em %d s; ciclo abortado.", timeout)
        return None
    except OSError as exc:
        log.error("Não foi possível executar o coletor do DNF: %s", exc)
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
        log.error("Falha ao consultar o DNF (código %s): %s", proc.returncode,
                  " | ".join(detail[-3:]) if detail else "sem detalhes")
        return None
    if payload.get("warning"):
        log.warning("%s", payload["warning"])
    updates = [Update(i["name"], i["installed"], i["candidate"], bool(i["security"])) for i in payload["updates"]]
    updates.sort(key=lambda u: (not u.security, u.name))
    return updates


def collect_main(argv):
    """Ponto de entrada do processo filho: imprime o resultado em JSON numa linha marcada."""
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(message)s")
    try:
        items, warning = _collect_in_process("--no-refresh" not in argv, "--strict-repos" not in argv,
                                         "--no-plugins" not in argv)
    except ImportError:
        sys.stderr.write("Módulo python3-dnf não encontrado (dnf install python3-dnf).\n")
        return 2
    except Exception as exc:
        sys.stderr.write("%s: %s\n" % (type(exc).__name__, exc))
        return 2
    sys.stdout.write(COLLECT_MARKER + json.dumps({"updates": items, "warning": warning}) + "\n")
    return 0


_reboot_warned = []


def _warn_reboot_unknown(detail):
    """Avisa uma vez só por execução: sem o needs-restarting não dá para saber se o servidor precisa reiniciar."""
    if not _reboot_warned:
        _reboot_warned.append(detail)
        log.warning("Não foi possível saber se o servidor precisa reiniciar (%s). Instale o dnf-utils "
                    "(dnf install dnf-utils).", detail)


def reboot_required():
    """Usa ``needs-restarting -r`` (pacote dnf-utils / dnf-plugins-core). Retorna ``(precisa, motivos)``."""
    detail = "needs-restarting não encontrado"
    for cmd in (["needs-restarting", "-r"], ["dnf", "-q", "needs-restarting", "-r"]):
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  universal_newlines=True, timeout=180)
        except subprocess.TimeoutExpired:
            detail = "needs-restarting não respondeu em 3 minutos"
            continue
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode == 0:
            return False, []
        if proc.returncode == 1:
            reasons = []
            for line in proc.stdout.splitlines():
                match = re.match(r"^\s*\*\s+(.+?)\s*$", line)
                if match:
                    reasons.append(match.group(1))
            return True, sorted(set(reasons))
        detail = "%s terminou com código %d" % (" ".join(cmd), proc.returncode)
    _warn_reboot_unknown(detail)
    return False, []


# Códigos do banco de transações do DNF (libdnf), iguais no EL8, EL9 e EL10 (conferido em Rocky, Alma e Oracle Linux).
ACTION_INSTALL = 1      # pacote instalado (inclusive o kernel novo: kernel é "installonly", não vira upgrade)
ACTION_UPGRADE = 6      # pacote novo de uma atualização
ACTION_UPGRADED = 7     # pacote antigo, substituído por uma atualização
STATE_DONE = 1


def repo_signature(patterns=DNF_WATCH):
    """Quando foram modificados os arquivos que o DNF/rpm mexem ao baixar metadados ou instalar pacotes."""
    items = []
    for pattern in patterns:
        for path in glob.glob(pattern):
            try:
                items.append((path, os.stat(path).st_mtime))
            except OSError:
                pass
    return tuple(sorted(items))


def repo_changed(previous, current, now, settle=REPO_SETTLE):
    """True se o DNF/rpm mexeu nos arquivos e já terminou (evita checar no meio de um 'dnf makecache')."""
    if current == previous:
        return False
    newest = max([mtime for _path, mtime in current] or [0.0])
    return now - newest >= settle


def short_name(name):
    return name


def _evr_text(epoch, version, release):
    return "%s%s-%s" % ("%s:" % epoch if epoch not in (0, "0", None, "") else "", version, release)


def read_dnf_history(path=DNF_HISTORY_DB, since_ts=0):
    """Lê as transações do DNF iniciadas desde ``since_ts`` e devolve as que atualizaram pacotes.

    Atualização = pacote com ação *Upgrade* ou kernel novo (instalado em paralelo, "installonly"). Instalar ou remover
    pacotes comuns não conta. Transações sem linha de comando (dnf-automatic, PackageKit... que usam a API) são
    marcadas como automáticas. Sucesso por pacote vem do próprio banco do DNF.
    """
    db = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=10)
    entries = []
    try:
        transactions = db.execute(
            "SELECT id, dt_begin, dt_end, user_id, cmdline, state FROM trans WHERE dt_begin >= ? ORDER BY id",
            (int(since_ts) - 1,)).fetchall()
        for tid, begin, end, uid, cmdline, state in transactions:
            rows = db.execute(
                "SELECT ti.action, ti.state, r.name, r.epoch, r.version, r.release FROM trans_item ti "
                "JOIN rpm r ON r.item_id = ti.item_id WHERE ti.trans_id = ? AND ti.action IN (?, ?, ?)",
                (tid, ACTION_INSTALL, ACTION_UPGRADE, ACTION_UPGRADED)).fetchall()
            old = {}
            for action, _item_state, name, epoch, version, release in rows:
                if action == ACTION_UPGRADED:
                    old[name] = _evr_text(epoch, version, release)
            upgrades = []
            for action, item_state, name, epoch, version, release in rows:
                if action == ACTION_UPGRADE or (action == ACTION_INSTALL and is_kernel_package(name)):
                    upgrades.append((name, old.get(name, "-"), _evr_text(epoch, version, release),
                                     item_state == STATE_DONE))
            cmdline = (cmdline or "").strip()
            automatic = cmdline == "" or "dnf-automatic" in cmdline
            error = "" if state in (STATE_DONE, None) or end is None else "transação com erro (estado %s)" % state
            entries.append(HistoryEntry(float(begin), None if end is None else float(end), cmdline,
                                        "" if uid in (None, -1, 4294967295) else str(uid), automatic, error, upgrades))
    finally:
        db.close()
    return entries


class Backend(object):
    LABEL = LABEL

    def __init__(self, history_path=DNF_HISTORY_DB, history_reader=None):
        self.history_path = history_path
        self.history_reader = history_reader or (lambda since: read_dnf_history(self.history_path, since))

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
        """Lê o histórico de transações do DNF e grava as que atualizaram pacotes (insumo do relatório)."""
        try:
            entries = self.history_reader(history.since_ts)
        except Exception as exc:        # banco do DNF ausente ou ilegível: segue sem histórico
            log.debug("Histórico do DNF indisponível: %s", exc)
            return True
        for entry in sorted(entries, key=lambda e: e.start_ts):
            if entry.automatic or not entry.upgrades or entry.start_ts < history.since_ts:
                continue            # dnf-automatic e afins (sem linha de comando) não são trabalho do administrador
            if history.has_run(entry.start_ts, entry.commandline):
                continue
            running = entry.end_ts is None
            if running and now - entry.start_ts < INPROGRESS_GRACE:
                continue            # a transação ainda pode estar em andamento
            results = [PackageResult(n, o, v, bool(ok) and not running and not entry.error)
                       for n, o, v, ok in entry.upgrades]
            if history.add_run(entry, results) is not None:
                log.info("Atualização registrada: %d pacote(s), %d com falha.",
                         len(results), sum(1 for r in results if not r.ok))
        return True


if __name__ == "__main__":
    sys.exit(collect_main(sys.argv[1:]))
