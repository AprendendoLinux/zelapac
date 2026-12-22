#!/bin/bash
# Roda DENTRO do contêiner. /work = raiz do repositório, com dist/ já construído.
# Os pacotes antigos (APT/DNF Monitor) foram descartados: a instalação antiga é simulada por um pacote vazio de mesmo
# nome, a configuração no formato antigo e o estado/histórico gerados por tests/docker/old_monitor.py.
set -euo pipefail
. /work/tests/docker/lib.sh
. /etc/os-release; echo "=== $PRETTY_NAME | $(python3 --version 2>&1 || true) ==="
if [ $FAM = apt ]; then
    NEW=$(ls /work/dist/zelapac_*_all.deb); PLUS=apt-monitor-plus; CLASSIC=apt-monitor; NAME=apt-monitor; LABEL=APT
    TEMPLATE=/work/packaging/deb/zelapac.conf
else
    for f in /work/dist/zelapac-*.noarch.rpm; do case "$f" in *.el7.*) ;; *) NEW=$f ;; esac; done; PLUS=dnf-monitor-plus; CLASSIC=dnf-monitor; NAME=dnf-monitor; LABEL=DNF
    TEMPLATE=/work/packaging/rpm/zelapac.conf
fi
OLDMON="python3 /work/tests/docker/old_monitor.py"
CONF=/etc/zelapac/zelapac.conf

step "Dependências e repositórios locais de teste"
if [ $FAM = apt ]; then
    if [ "${VERSION_CODENAME:-}" = bullseye ]; then
        printf 'deb http://archive.debian.org/debian bullseye main\ndeb http://archive.debian.org/debian-security bullseye-security main\n' > /etc/apt/sources.list
        echo 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/99archive; rm -f /etc/apt/sources.list.d/*
    fi
    apt-get update -qq >/dev/null
    apt-get install -y -qq python3-apt apt-utils iproute2 ca-certificates dpkg-dev python3-requests tzdata >/dev/null
    # Em algumas imagens isso atualiza a libc6 depois do "boot" (início do contêiner), e o Zelapac avisaria que é
    # preciso reiniciar. Simula um reinício depois das dependências; o reinício pendente tem um passo próprio.
    touch -d '2000-01-01' /var/lib/dpkg/info/*.list
    mkdir /etc/apt/disabled; mv /etc/apt/sources.list /etc/apt/disabled/ 2>/dev/null || true; mv /etc/apt/sources.list.d/* /etc/apt/disabled/ 2>/dev/null || true
else
    # yum-utils fornece o dnf-utils (needs-restarting), que o pacote exige; os repositórios saem do ar logo abaixo
    dnf -y -q install python3 python3-dnf rpm-build createrepo_c iproute tzdata yum-utils >/dev/null
    mkdir /etc/yum.repos.d/disabled; mv /etc/yum.repos.d/*.repo /etc/yum.repos.d/disabled/
fi
for p in demo-a demo-b demo-c; do demo $p 1.0 base; done; refresh_repo base; update_lists
pkg_install demo-a demo-b demo-c >/dev/null
for p in demo-a demo-b demo-c; do demo $p 2.0 upd; done; refresh_repo upd; update_lists
python3 /work/tests/docker/mock_servers.py > /tmp/mock.out 2>&1 &
MOCK=$!
wait_for '[ -f /tmp/mock.json ]' 20 || { cat /tmp/mock.out; die "mock não subiu"; }
ok "3 pacotes atualizáveis"

fill_conf(){ # fill_conf <arquivo>: canais do administrador apontando para o mock
    sed -i 's#^BOT_TOKEN=seu_bot_token_aqui#BOT_TOKEN=123456789:AAEhBP0av28dEXAMPLEexampleTOKEN_xyz12#; s/^CHAT_IDS=12345678, 87654321/CHAT_IDS=111/;
        s#^\#API_BASE=https://api.telegram.org#API_BASE=http://127.0.0.1:8081#; s/^SMTP_SERVER=smtp.seuservidor.com/SMTP_SERVER=127.0.0.1/;
        s/^SMTP_PORT=587/SMTP_PORT=2525/; s/^SMTP_SECURITY=auto/SMTP_SECURITY=none/; s/^SMTP_USER=alerta@seuservidor.com/SMTP_USER=/; s/^SMTP_PASS=sua_senha_segura/SMTP_PASS=/;
        s/^SENDER_EMAIL=alerta@seuservidor.com/SENDER_EMAIL=monitor@example.com/; s/^RECIPIENT_EMAILS=admin@seuservidor.com.*/RECIPIENT_EMAILS=ops@example.com/' "$1"
}
client_conf(){ # as seções do cliente já existem comentadas no modelo do Plus: preenche dentro delas
    sed -i 's/^#ADMIN_NAME=.*/ADMIN_NAME=Maria Souza/
        /^\[ClientTelegram\]/a BOT_TOKEN=987654321:AAFclientEXAMPLEexampleTOKEN_abcd1234\nCHAT_IDS=999\nAPI_BASE=http://127.0.0.1:8081
        /^\[ClientEmail\]/a SMTP_SERVER=127.0.0.1\nSMTP_PORT=2525\nSMTP_SECURITY=none\nSENDER_EMAIL=suporte@example.com\nRECIPIENT_EMAILS=cliente@example.com' "$1"
}

old_install(){ # old_install <pacote> plus|classico: pacote vazio de mesmo nome e a configuração no formato antigo
    local pkg=$1 conf=/etc/$1/$NAME.conf
    if [ $FAM = apt ]; then mkdeb "$pkg" 1.0 /srv/old; dpkg -i "/srv/old/${pkg}_1.0_all.deb" >/dev/null; else mkrpm "$pkg" 1.0 /srv/old; rpm -i "/srv/old/$pkg-1.0-1.noarch.rpm"; fi
    mkdir -p "/etc/$pkg"
    if [ "$2" = plus ]; then
        sed -e "s/^SENDER_NAME=Zelapac/SENDER_NAME=$LABEL Monitor Plus/; s/^# >>> Zelapac >>>/# >>> $LABEL Monitor Plus >>>/" \
            -e "s#^\#LOG_FILE=.*#LOG_FILE=#; s#^\#STATE_FILE=.*#STATE_FILE=/var/lib/$pkg/state.json#; s#^\#DB_FILE=.*#DB_FILE=/var/lib/$pkg/history.db#" "$TEMPLATE" > "$conf"
    else
        sed -e '/^# >>> Zelapac >>>/,$d' -e "s/^SENDER_NAME=Zelapac/SENDER_NAME=$LABEL Monitor/" "$TEMPLATE" > "$conf"
    fi
}

step "Versão antiga (Plus) em uso: alerta, histórico e estado"
old_install $PLUS plus || die "Plus antigo não instalou"
OC=/etc/$PLUS/$NAME.conf
fill_conf $OC; client_conf $OC
$OLDMON -c $OC --once >/tmp/old.log 2>&1 || { cat /tmp/old.log; die "Plus antigo falhou"; }
$OLDMON -c $OC --report >>/tmp/old.log 2>&1 || true          # cria o history.db
sleep 2; pkg_upgrade demo-c >/dev/null; $OLDMON -c $OC --report >>/tmp/old.log 2>&1 || { cat /tmp/old.log; die "relatório antigo"; }
$OLDMON -c $OC --once >>/tmp/old.log 2>&1; settle
[ -f /var/lib/$PLUS/state.json ] && [ -f /var/lib/$PLUS/history.db ] && ok "Plus antigo com estado e histórico" || { cat /tmp/old.log; die "sem dados antigos"; }
RUNS=$(python3 -I -c "import sqlite3;print(sqlite3.connect('/var/lib/$PLUS/history.db').execute('select count(*) from runs').fetchone()[0])")

step "Instala o Zelapac por cima"
pkg_install_log "$NEW" > /tmp/migrate.log 2>&1 || { cat /tmp/migrate.log; die "instalação do Zelapac falhou"; }
installed $PLUS && die "o Plus antigo continua instalado" || ok "pacote antigo removido pelo gerenciador"
grep -q "migrada para $CONF" /tmp/migrate.log && ok "aviso de migração" || { cat /tmp/migrate.log; die "sem aviso"; }
grep -q '^ADMIN_NAME=Maria Souza' $CONF && grep -q 'AAEhBP0av28d' $CONF && [ "$(grep -c '^\[Telegram\]' $CONF)" = 1 ] && [ "$(grep -c '^\[Report\]' $CONF)" = 1 ] && ok "configuração migrada, sem seções duplicadas" || { cat $CONF; die "conf"; }
[ "$(stat -c %a $CONF)" = 600 ] && ok "conf 600" || die "modo do conf"
[ -f /var/lib/zelapac/state.json ] && [ "$(python3 -I -c "import sqlite3;print(sqlite3.connect('/var/lib/zelapac/history.db').execute('select count(*) from runs').fetchone()[0])")" = "$RUNS" ] && [ "$RUNS" -ge 1 ] && ok "estado e histórico migrados ($RUNS execução)" || die "dados não migrados"
grep -q '^zelapac 1\.' <<<"$(zelapac --version)" && ok "$(zelapac --version)" || die "versão"
OUT=$(zelapac --check-config 2>&1); grep -q 'Canais ativos: telegram, email' <<<"$OUT" && grep -q 'Relatório ao cliente: telegram, email' <<<"$OUT" && ok "--check-config com os 4 canais" || die "$OUT"

step "Sem alerta repetido; alerta novo e relatório com atualização real"
N=$(num "len(d['telegram'])")
zelapac --once >/tmp/once.log 2>&1 || { cat /tmp/once.log; die "--once"; }; settle
[ "$(num "len(d['telegram'])")" = "$N" ] && ok "pendências já avisadas não se repetem" || { cat /tmp/once.log; die "repetiu alerta"; }
sleep 2; pkg_upgrade demo-a >/dev/null
zelapac --report >/tmp/report.log 2>&1 || { cat /tmp/report.log; die "--report"; }; settle
expect "cliente recebe: 1 atualização, 1 pacote com sucesso" "any(m['body']['chat_id']=='999' and 'Maria Souza atualizou o servidor 1 vez' in m['body']['text'] and 'Com sucesso: <b>1</b>' in m['body']['text'] for m in d['telegram'][$N:])"
expect "e-mail ao cliente cita demo-a, com a marca nova" "any(e['to']=='cliente@example.com' and 'demo-a' in e['text/html'] and 'Zelapac' in e['text/html'] for e in d['email'])"
N=$(num "len(d['telegram'])"); zelapac --test-notify >/dev/null 2>&1 || die "--test-notify"; settle
expect "teste: admin e cliente" "len(d['telegram'])==$N+2"

step "Daemon: detecta atualização nova sem esperar o intervalo"
zelapac > /tmp/daemon.log 2>&1 & DPID=$!
sleep 8; N=$(num "len(d['telegram'])")
demo demo-a 3.0 upd; refresh_repo upd; update_lists
wait_for "[ \$(num \"len(d['telegram'])\") -gt $N ]" 150 || { cat /tmp/daemon.log; die "sem alerta imediato"; }
grep -q 'mudou as listas/pacotes' /tmp/daemon.log && ok "alerta imediato" || { cat /tmp/daemon.log; die "não foi pela detecção"; }
# o e-mail sai depois do Telegram: espera chegar antes de conferir
wait_for "[ \$(num \"any('demo-a' in e.get('text/plain','') and '3.0' in e.get('text/plain','') for e in d['email'])\") = True ]" 60 || true
expect "o alerta cita demo-a 3.0 e manda falar com o analista" "any('demo-a' in e.get('text/plain','') and '3.0' in e.get('text/plain','') and 'Analista de Infraestrutura' in e.get('text/html','') and 'sudo ' not in e.get('text/html','') for e in d['email'])"
kill -TERM $DPID; wait $DPID && ok "SIGTERM limpo" || die "saída do daemon"

step "Reinício pendente: avisa uma vez e não repete no mesmo dia"
if [ $FAM = apt ]; then
    CRIT=intel-microcode; mkdeb $CRIT 99 /srv/reboot; dpkg -i /srv/reboot/${CRIT}_99_all.deb >/dev/null
else
    grep -qx 'dnf-utils' <<<"$(rpm -q --requires zelapac)" && ok "o pacote exige o dnf-utils" || die "sem Requires: dnf-utils"
    command -v needs-restarting >/dev/null && ok "needs-restarting instalado" || die "sem needs-restarting"
    CRIT=microcode_ctl; mkrpm $CRIT 99 /srv/reboot; rpm -i /srv/reboot/$CRIT-99-1.noarch.rpm
fi
N=$(num "len(d['telegram'])")
zelapac --once >/tmp/reboot.log 2>&1 || { cat /tmp/reboot.log; die "--once"; }; settle
grep -q 'saber se o servidor precisa reiniciar' /tmp/reboot.log && { cat /tmp/reboot.log; die "needs-restarting falhou"; }
expect "aviso de reinicialização cita $CRIT" "any('Reinicialização necessária' in m['body']['text'] and '$CRIT' in m['body']['text'] for m in d['telegram'][$N:])"
python3 -I -c "import json,sys; s=json.load(open('/var/lib/zelapac/state.json')); sys.exit(not (s['reboot_notified'] and s['reboot_since'] > 0))" \
    && ok "estado guarda desde quando o reinício está pendente" || die "estado"
N=$(num "len(d['telegram'])"); zelapac --once >/dev/null 2>&1; settle
[ "$(num "len(d['telegram'])")" = "$N" ] && ok "sem repetir antes de 1 dia" || die "repetiu o aviso de reinicialização"
grep -q 'Lembrete de reinicialização pendente: a cada 1 dia' <<<"$(zelapac --check-config 2>&1)" && ok "lembrete diário por padrão" || die "lembrete"
pkg_remove $CRIT >/dev/null 2>&1 || true

step "Remoção"
pkg_remove zelapac >/dev/null 2>&1
[ ! -e /usr/sbin/zelapac ] && ok "removido" || die "sobrou"
if [ $FAM = apt ]; then [ ! -e /etc/zelapac ] && [ ! -e /var/lib/zelapac ] && ok "purge limpo" || die "sobras"; fi
rm -rf /etc/zelapac "/etc/${PLUS:?}" "/etc/${CLASSIC:?}" "/var/lib/${PLUS:?}" "/var/lib/${CLASSIC:?}"

step "Migração a partir do clássico"
old_install $CLASSIC classico || die "clássico não instalou"
OC=/etc/$CLASSIC/$NAME.conf
sed -i 's/^BOT_TOKEN=.*/BOT_TOKEN=111111111:AAEclassicEXAMPLEexampleTOKEN_abcd1/; s/^CHAT_IDS=.*/CHAT_IDS=111/; s/^CHECK_INTERVAL_HOURS=.*/CHECK_INTERVAL_HOURS=2/' $OC
pkg_install_log "$NEW" > /tmp/migrate2.log 2>&1 || { cat /tmp/migrate2.log; die "instalação sobre o clássico"; }
installed $CLASSIC && die "clássico continua" || ok "clássico removido"
grep -q '^CHECK_INTERVAL_HOURS=2' $CONF && grep -q 'AAEclassic' $CONF && [ "$(grep -c '^\[Report\]' $CONF)" = 1 ] && ok "conf do clássico copiada + seções do cliente" || { cat /tmp/migrate2.log; cat $CONF; die "conf"; }
zelapac --check-config >/dev/null 2>&1 && ok "configuração válida" || die "inválida"
kill $MOCK 2>/dev/null || true
echo; echo "✅ $PRETTY_NAME: tudo OK"
