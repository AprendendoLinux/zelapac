#!/bin/sh
# Migra configuração, estado e histórico do APT Monitor / DNF Monitor (clássico ou Plus) para o Zelapac.
# Chamado pela instalação do pacote. Nunca sobrescreve um .conf do Zelapac já preenchido nem dados já existentes.
# ROOT permite testar em outro diretório (padrão: vazio).
R="${ROOT:-}"
CONF="$R/etc/zelapac/zelapac.conf"
DATA="$R/var/lib/zelapac"

is_template() { grep -q '^BOT_TOKEN=seu_bot_token_aqui' "$1" 2>/dev/null && grep -q '^SMTP_SERVER=smtp.seuservidor.com' "$1" 2>/dev/null; }

# Ordem de preferência: edições Plus antes das clássicas (têm as seções do cliente e o histórico).
for OLD in apt-monitor-plus:apt-monitor dnf-monitor-plus:dnf-monitor apt-monitor:apt-monitor dnf-monitor:dnf-monitor; do
    PKG=${OLD%:*}; NAME=${OLD#*:}
    OLD_CONF="$R/etc/$PKG/$NAME.conf"
    # o rpm renomeia para .rpmsave a configuração alterada de um pacote removido
    [ -f "$OLD_CONF" ] || OLD_CONF="$OLD_CONF.rpmsave"
    [ -f "$OLD_CONF" ] || continue
    is_template "$OLD_CONF" && continue

    if [ -z "$R" ] && [ -d /run/systemd/system ]; then
        systemctl stop "$PKG.service" >/dev/null 2>&1 || :
        systemctl disable "$PKG.service" >/dev/null 2>&1 || :
    fi

    if is_template "$CONF"; then
        tmp="$CONF.migrando"
        ( umask 077
          # caminhos antigos explícitos voltam ao padrão; o remetente passa a se chamar Zelapac
          sed -e 's/^[[:space:]]*\(LOG_FILE\|STATE_FILE\|DB_FILE\)[[:space:]]*=.*\(apt\|dnf\)-monitor.*/#&/' \
              -e 's/^\(SENDER_NAME[[:space:]]*=[[:space:]]*\)\(APT\|DNF\) Monitor\( Plus\)\{0,1\}[[:space:]]*$/\1Zelapac/' \
              -e 's/^# >>> \(APT\|DNF\) Monitor Plus >>>/# >>> Zelapac >>>/' "$OLD_CONF" > "$tmp"
          if ! grep -q '^\[Report\]' "$tmp" && ! grep -q '^# >>> Zelapac >>>' "$tmp"; then
              printf '\n\n' >> "$tmp"
              sed -n '/^# >>> Zelapac >>>/,$p' "$CONF" >> "$tmp"
          fi )
        chmod 0600 "$tmp"
        mv "$tmp" "$CONF"
        echo "zelapac: configuração de $OLD_CONF migrada para $CONF." >&2
    fi

    mkdir -p "$DATA"
    for f in state.json history.db; do
        if [ -f "$R/var/lib/$PKG/$f" ] && [ ! -e "$DATA/$f" ]; then
            cp -p "$R/var/lib/$PKG/$f" "$DATA/$f"
            chmod 0600 "$DATA/$f"
            echo "zelapac: $f anterior migrado." >&2
        fi
    done
    break
done
exit 0
