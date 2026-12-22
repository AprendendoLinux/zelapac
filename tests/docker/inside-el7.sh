#!/bin/bash
# Roda DENTRO de um contêiner centos:7. /work = raiz do repositório, com dist/ já construído.
# Testa o pacote legacy (YUM): instalação, alerta (kernel e segurança), relatório pelo histórico do YUM,
# detecção imediata, migração a partir do dnf-monitor e remoção.
set -euo pipefail
. /work/tests/docker/lib.sh
FAM=yum; export FAM   # usado pelas funções de lib.sh
update_lists(){ yum -q clean expire-cache >/dev/null; yum -q makecache >/dev/null 2>&1; }
pkg_install(){ yum -y -q install "$@"; }
pkg_upgrade(){ yum -y -q update "$@"; }
dnfrepo(){
  createrepo -q "$1" >/dev/null
  if [ -n "${3:-}" ]; then modifyrepo --mdtype=updateinfo "$3" "$1/repodata" >/dev/null; fi
  printf '[%s]\nname=%s\nbaseurl=file://%s\nenabled=1\ngpgcheck=0\nmetadata_expire=0\n' "$2" "$2" "$1" > "/etc/yum.repos.d/$2.repo"
}
demo(){ mkdir -p /srv/$3; mkrpm "$1" "$2" /srv/$3; }
# o contêiner roda com locale C (Python 3.6 lê arquivos em ASCII): o mock.json é lido como UTF-8 explicitamente
mock(){ python3 -I -c "import json,sys; d=json.load(open('/tmp/mock.json',encoding='utf-8')); print(bool(eval(sys.argv[1])))" "$1"; }
num(){ python3 -I -c "import json,sys; d=json.load(open('/tmp/mock.json',encoding='utf-8')); print(eval(sys.argv[1]))" "$1"; }
. /etc/os-release
NEW=$(ls /work/dist/zelapac-*.el7.noarch.rpm); CONF=/etc/zelapac/zelapac.conf

step "Dependências (vault do CentOS 7)"
rm -f /etc/yum.repos.d/*.repo
for r in os updates; do printf '[%s]\nname=%s\nbaseurl=https://archive.kernel.org/centos-vault/7.9.2009/%s/$basearch/\n        https://mirror.nsc.liu.se/centos-store/7.9.2009/%s/$basearch/\n        https://vault.centos.org/7.9.2009/%s/$basearch/\ngpgcheck=1\ngpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-CentOS-7\n' $r $r $r $r $r; done > /etc/yum.repos.d/vault.repo
for _ in 1 2 3; do yum -y -q install python3 rpm-build createrepo yum-utils iproute >/tmp/deps.log 2>&1 && break; sleep 10; done; rpm -q python3 rpm-build createrepo >/dev/null || { tail /tmp/deps.log; die "dependências"; }
echo "=== $PRETTY_NAME | $(python3 --version) | $(rpm -q yum) ==="
mkdir /etc/yum.repos.d/disabled; mv /etc/yum.repos.d/vault.repo /etc/yum.repos.d/disabled/
for p in demo-a demo-b demo-c; do demo $p 1.0 base; done; demo kernel 5.0 base; dnfrepo /srv/base base; update_lists   # kernel 5.x: o glibc conflita com kernel < 2.6.32
pkg_install demo-a demo-b demo-c kernel >/dev/null
for p in demo-a demo-b demo-c; do demo $p 2.0 upd; done; demo kernel 5.1 upd
cat > /tmp/updateinfo.xml <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<updates><update from="t@t" status="stable" type="security" version="1"><id>CESA-2026:0001</id><title>demo-b</title>
<issued date="2026-12-16 00:00:00"/><description>falha</description><pkglist><collection short="t"><name>t</name>
<package name="demo-b" version="2.0" release="1" epoch="0" arch="noarch" src="demo-b-2.0-1.src.rpm"><filename>demo-b-2.0-1.noarch.rpm</filename></package>
</collection></pkglist></update></updates>
XML
dnfrepo /srv/upd upd /tmp/updateinfo.xml; update_lists
python3 /work/tests/docker/mock_servers.py > /tmp/mock.out 2>&1 &
MOCK=$!
wait_for '[ -f /tmp/mock.json ]' 20 || { cat /tmp/mock.out; die "mock não subiu"; }
ok "4 pacotes atualizáveis (um é o kernel, um é de segurança)"

fill_conf(){
    sed -i 's#^BOT_TOKEN=seu_bot_token_aqui#BOT_TOKEN=123456789:AAEhBP0av28dEXAMPLEexampleTOKEN_xyz12#; s/^CHAT_IDS=12345678, 87654321/CHAT_IDS=111/;
        s#^\#API_BASE=https://api.telegram.org#API_BASE=http://127.0.0.1:8081#; s/^SMTP_SERVER=smtp.seuservidor.com/SMTP_SERVER=127.0.0.1/;
        s/^SMTP_PORT=587/SMTP_PORT=2525/; s/^SMTP_SECURITY=auto/SMTP_SECURITY=none/; s/^SMTP_USER=alerta@seuservidor.com/SMTP_USER=/; s/^SMTP_PASS=sua_senha_segura/SMTP_PASS=/;
        s/^SENDER_EMAIL=alerta@seuservidor.com/SENDER_EMAIL=monitor@example.com/; s/^RECIPIENT_EMAILS=admin@seuservidor.com.*/RECIPIENT_EMAILS=ops@example.com/' "$1"
}

step "Migração a partir do dnf-monitor (como no srvcn06)"
# o pacote antigo foi descartado: um pacote vazio de mesmo nome e a configuração no formato dele
mkrpm dnf-monitor 1.1.1 /srv/old; rpm -i /srv/old/dnf-monitor-1.1.1-1.noarch.rpm || die "dnf-monitor não instalou"
mkdir -p /etc/dnf-monitor; OC=/etc/dnf-monitor/dnf-monitor.conf
cat > $OC <<'CONF'
[Telegram]
BOT_TOKEN=123456789:AAEhBP0av28dEXAMPLEexampleTOKEN_xyz12
CHAT_IDS=111
API_BASE=http://127.0.0.1:8081

[Monitor]
CHECK_INTERVAL_HOURS=2

[Email]
SMTP_SERVER=127.0.0.1
SMTP_PORT=2525
SMTP_SECURITY=none
SENDER_NAME=DNF Monitor
SENDER_EMAIL=monitor@example.com
RECIPIENT_EMAILS=ops@example.com
CONF
yum -y install "$NEW" > /tmp/migrate.log 2>&1 || { cat /tmp/migrate.log; die "instalação do Zelapac falhou"; }
rpm -q dnf-monitor >/dev/null && die "dnf-monitor continua instalado" || ok "dnf-monitor substituído (Obsoletes)"
grep -q "migrada para $CONF" /tmp/migrate.log && ok "aviso de migração" || { cat /tmp/migrate.log; die "sem aviso"; }
grep -q '^CHECK_INTERVAL_HOURS=2' $CONF && grep -q 'AAEhBP0av28d' $CONF && [ "$(grep -c '^\[Report\]' $CONF)" = 1 ] && ok "configuração migrada" || { cat $CONF; die "conf"; }
[ "$(stat -c %a $CONF)" = 600 ] && ok "conf 600" || die "modo do conf"
grep -q zelapac-legacy <<<"$(rpm -q --provides zelapac)" && ok "$(rpm -q zelapac) (provides zelapac-legacy)" || die "provides"
OUT=$(zelapac --check-config 2>&1); grep -q 'Canais ativos: telegram, email' <<<"$OUT" && ok "--check-config" || die "$OUT"

step "Alerta: kernel crítico e segurança"
zelapac --once >/tmp/once.log 2>&1 || { cat /tmp/once.log; die "--once"; }; settle
expect "Telegram cita os 4 pacotes" "any(all(p in m['body']['text'] for p in ('demo-a','demo-b','demo-c','kernel')) for m in d['telegram'])"
expect "kernel marcado como crítico" "any('ATUALIZA' in m['body']['text'] and 'DE KERNEL' in m['body']['text'] for m in d['telegram'])"
expect "demo-b marcado como segurança" "any('demo-b (1.0-1 -> 2.0-1) [seguran' in e.get('text/plain','') for e in d['email'])"
expect "e-mail manda falar com o analista, sem o comando do YUM" "any('Analista de Infraestrutura' in e.get('text/html','') and 'yum update' not in e.get('text/html','') for e in d['email'])"
N=$(num "len(d['telegram'])"); zelapac --once >/tmp/once2.log 2>&1; settle
[ "$(num "len(d['telegram'])")" = "$N" ] && ok "sem alerta repetido" || die "repetiu"

step "Relatório ao cliente pelo histórico do YUM"
sed -i 's/^#ADMIN_NAME=.*/ADMIN_NAME=Maria Souza/
    /^\[ClientTelegram\]/a BOT_TOKEN=987654321:AAFclientEXAMPLEexampleTOKEN_abcd1234\nCHAT_IDS=999\nAPI_BASE=http://127.0.0.1:8081' $CONF
zelapac --report >/tmp/r0.log 2>&1 || { cat /tmp/r0.log; die "--report inicial"; }
sleep 2; yum -y -q update demo-a demo-c >/dev/null
zelapac --report >/tmp/report.log 2>&1 || { cat /tmp/report.log; die "--report"; }; settle
expect "cliente: 1 atualização, 2 pacotes com sucesso" "any(m['body']['chat_id']=='999' and 'Maria Souza atualizou o servidor 1 vez' in m['body']['text'] and 'Com sucesso: <b>2</b>' in m['body']['text'] for m in d['telegram'])"

step "Daemon: detecta atualização nova sem esperar o intervalo"
T0=$(date +%s); python2 /usr/libexec/zelapac/zelapac_yum_collect.py >/dev/null || die "coletor"; T1=$(date +%s)
python2 /usr/libexec/zelapac/zelapac_yum_collect.py --no-refresh >/dev/null; T2=$(date +%s)
ok "coletor do YUM: $((T1-T0)) s (com refresh), $((T2-T1)) s (sem)"
T0=$(date +%s); needs-restarting -r >/dev/null 2>&1 || true; ok "needs-restarting: $(( $(date +%s)-T0 )) s"
zelapac -v > /tmp/daemon.log 2>&1 & DPID=$!
sleep 3; wait_for '! pgrep -f zelapac_yum_collect >/dev/null' 120; sleep 3; N=$(num "len(d['telegram'])")
demo demo-a 3.0 upd; dnfrepo /srv/upd upd /tmp/updateinfo.xml; update_lists
wait_for "[ \$(num \"len(d['telegram'])\") -gt $N ]" 150 || { cat /tmp/daemon.log; die "sem alerta imediato"; }
grep -qh 'O YUM mudou as listas/pacotes' /tmp/daemon.log /var/log/zelapac.log && ok "alerta imediato após yum makecache" || { cat /tmp/daemon.log; tail -25 /var/log/zelapac.log; die "não foi pela detecção"; }
kill -HUP $DPID; sleep 2; kill -0 $DPID && ok "SIGHUP (reload) mantém o serviço" || die "HUP derrubou"
kill -TERM $DPID; wait $DPID && ok "SIGTERM limpo" || die "saída do daemon"
grep -qihE 'traceback|\[ERROR\]' /tmp/daemon.log /var/log/zelapac.log && { cat /tmp/daemon.log; die "traceback no log"; } || ok "log sem erros"

step "Reinício pendente"
grep -q 'Lembrete de reinicialização pendente: a cada 1 dia' <<<"$(zelapac --check-config 2>&1)" && ok "lembrete diário por padrão" || die "lembrete"
grep -qh 'saber se o servidor precisa reiniciar' /tmp/daemon.log /var/log/zelapac.log && die "needs-restarting falhou" || ok "needs-restarting respondeu"
if needs-restarting -r >/dev/null 2>&1; then
    ok "nada pede reinício neste contêiner"
else
    python3 -I -c "import json,sys; s=json.load(open('/var/lib/zelapac/state.json')); sys.exit(not (s['reboot_notified'] and s['reboot_since'] > 0))" \
        && ok "reinício pendente avisado e guardado no estado" || die "estado do reinício"
fi

step "Remoção"
yum -y -q remove zelapac >/dev/null 2>&1
[ ! -e /usr/sbin/zelapac ] && [ ! -e /usr/libexec/zelapac ] && ok "removido" || die "sobrou"
kill $MOCK 2>/dev/null || true
echo; echo "✅ $PRETTY_NAME (legacy): tudo OK"
