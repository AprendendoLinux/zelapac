#!/usr/bin/python2
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Zelapac legacy (EL7): processo filho que consulta o YUM.

A API do YUM só existe em Python 2, então este arquivo roda com ``/usr/bin/python2`` e não importa
nada do Zelapac. Imprime o resultado numa linha JSON marcada (mesmo formato do coletor do DNF).
"""

import json
import sys
import time

COLLECT_MARKER = "@@ZELAPAC-JSON@@"
LOCK_WAIT = 300         # segundos esperando outro yum terminar


def evr(epoch, version, release):
    return "%s%s-%s" % ("%s:" % epoch if epoch not in (0, "0", None, "") else "", version, release)


def collect(update_cache=True, skip_broken=True, load_plugins=True):
    import yum
    from yum import Errors

    yb = yum.YumBase()
    yb.preconf.debuglevel = 0
    yb.preconf.errorlevel = 0
    yb.preconf.init_plugins = load_plugins       # versionlock e afins respeitados
    try:
        yb.conf
        deadline = time.time() + LOCK_WAIT
        while True:
            try:
                yb.doLock()
                break
            except Errors.LockError:
                if time.time() > deadline:
                    raise RuntimeError("o yum continua travado por outro processo")
                time.sleep(5)
        if update_cache:
            yb.cleanExpireCache()               # equivalente a "yum clean expire-cache" + makecache
        else:
            yb.conf.cache = 1
        for repo in yb.repos.listEnabled():
            if skip_broken:
                repo.skip_if_unavailable = True  # um repositório fora do ar não cega o monitor

        security = set()
        items = []
        try:
            upinfo = yb.upinfo
        except Exception:
            upinfo = None                       # sem updateinfo (o CentOS não publica): segue sem segurança
        for new, old in yb.up.getUpdatesTuples():
            name, _arch, epoch, version, release = new
            sec = False
            if upinfo is not None:
                try:
                    notice = upinfo.get_notice((name, version, release))
                    sec = bool(notice) and notice["type"] == "security"
                except Exception:
                    sec = False
            if sec:
                security.add(name)
            items.append({"name": name, "installed": evr(old[2], old[3], old[4]),
                          "candidate": evr(epoch, version, release), "security": sec})

        # kernel e outros "installonly" não aparecem como atualização: compara com o mais novo instalado
        seen = set(i["name"] for i in items)
        installonly = set(getattr(yb.conf, "installonlypkgs", []) or [])
        for po in yb.pkgSack.returnNewestByName() if installonly else []:
            if po.name not in installonly or po.name in seen:
                continue
            inst = yb.rpmdb.searchNames([po.name])
            if not inst:
                continue
            newest = max(inst)
            if po.verGT(newest):
                items.append({"name": po.name, "installed": evr(newest.epoch, newest.version, newest.release),
                              "candidate": evr(po.epoch, po.version, po.release), "security": False})

        # um item por nome (várias arquiteturas viram um só)
        result = {}
        for item in items:
            if item["name"] not in result:
                result[item["name"]] = item
        return list(result.values()), None
    finally:
        try:
            yb.closeRpmDB()
            yb.doUnlock()
        except Exception:
            pass


def main(argv):
    try:
        items, warning = collect("--no-refresh" not in argv, "--strict-repos" not in argv,
                                 "--no-plugins" not in argv)
    except ImportError:
        sys.stderr.write("Módulo yum do Python 2 não encontrado.\n")
        return 2
    except Exception as exc:
        sys.stderr.write("%s: %s\n" % (type(exc).__name__, exc))
        return 2
    sys.stdout.write(COLLECT_MARKER + json.dumps({"updates": items, "warning": warning}) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
