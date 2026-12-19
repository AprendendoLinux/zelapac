#!/bin/bash
# Dentro de um contêiner com systemd: o serviço instalado sobe, alerta e para limpo, com o hardening ativo.
set -euo pipefail
. /work/tests/docker/lib.sh
if [ $FAM = apt ]; then
    apt-get update -qq >/dev/null; apt-get install -y -qq python3-apt iproute2 tzdata ca-certificates python3 apt-utils >/dev/null
    mkdir -p /etc/apt/disabled; mv /etc/apt/sources.list /etc/apt/disabled/ 2>/dev/null || true; mv /etc/apt/sources.list.d/* /etc/apt/disabled/ 2>/dev/null || true
    NEW=$(ls /work/dist/zelapac_*_all.deb)
else
    dnf -y -q install python3 python3-dnf rpm-build createrepo_c iproute tzdata yum-utils >/dev/null   # yum-utils: dnf-utils, exigido pelo pacote
    mkdir -p /etc/yum.repos.d/disabled; mv /etc/yum.repos.d/*.repo /etc/yum.repos.d/disabled/
    for f in /work/dist/zelapac-*.noarch.rpm; do case "$f" in *.el7.*) ;; *) NEW=$f ;; esac; done
fi
demo demo-a 1.0 base; refresh_repo base; update_lists; pkg_install demo-a >/dev/null
demo demo-a 2.0 upd; refresh_repo upd; update_lists
pkg_install "$NEW" >/dev/null 2>&1
systemctl is-enabled --quiet zelapac && ok "habilitado" || die "não habilitado"
# Pacote crítico instalado depois do boot e ANTES de o serviço subir: o serviço tem de perceber mesmo com o /proc
# próprio que o isolamento do systemd monta (a data de /proc/1 ali é a do início do serviço, não a do boot).
if [ $FAM = apt ]; then CRIT=intel-microcode; mkdeb $CRIT 99 /srv/reboot; dpkg -i /srv/reboot/${CRIT}_99_all.deb >/dev/null
else CRIT=microcode_ctl; mkrpm $CRIT 99 /srv/reboot; rpm -i /srv/reboot/$CRIT-99-1.noarch.rpm; fi
sleep 2
python3 /work/tests/docker/mock_servers.py > /tmp/mock.out 2>&1 &
wait_for '[ -f /tmp/mock.json ]' 20 || die mock
printf '[Telegram]\nBOT_TOKEN=123456789:AAEhBP0av28dEXAMPLEexampleTOKEN_xyz12\nCHAT_IDS=1\nAPI_BASE=http://127.0.0.1:8081\n' > /etc/zelapac/zelapac.conf
systemctl restart zelapac
wait_for '[ $(num "len(d[\"telegram\"])") -ge 1 ]' 90 || { journalctl -u zelapac --no-pager | tail -20; die "sem alerta"; }
ok "alerta enviado pelo serviço"
wait_for 'grep -q "\"reboot_notified\": true" /var/lib/zelapac/state.json' 30 && ok "o serviço percebe o reinício pendente de antes de ele subir" \
    || { cat /var/lib/zelapac/state.json; die "o serviço não percebeu o reinício pendente"; }
systemctl is-active --quiet zelapac && ok "ativo" || die "caiu"
grep -qiE 'Traceback|Read-only file system|Falha ao' <<<"$(journalctl -u zelapac --no-pager)" && { journalctl -u zelapac --no-pager | tail -20; die "erros no journal"; }
[ -f /var/lib/zelapac/history.db ] && ok "histórico criado" || die "sem history.db"
systemctl reload zelapac; sleep 3; grep -q 'recarregada' <<<"$(journalctl -u zelapac --no-pager)" && ok "reload" || die "reload"
systemctl stop zelapac; [ "$(systemctl show zelapac -p ExecMainStatus --value)" = 0 ] && ok "parada limpa" || die "parada"
echo "✅ systemd OK"
