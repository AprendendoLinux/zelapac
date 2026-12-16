# Exemplo de configuração completa

Arquivo `/etc/zelapac/zelapac.conf` (modo `0600`), com dados **fictícios**. Ele é carregado pelos testes, então
copiar e colar gera um arquivo válido. Referência de cada chave: [Referência de configuração](configuracao.md).

```ini
[Telegram]
BOT_TOKEN=123456789:AAExExemploDeTokenDoBotDoAnalista01
# Insira os IDs separados por vírgula
CHAT_IDS=12345678

[Monitor]
# Tempo de rotação e verificação em horas (pode usar decimais, ex: 0.5 para 30 min)
CHECK_INTERVAL_HOURS=1

[Email]
# E-mail do(s) analista(s): recebem os alertas de atualização disponível.
SMTP_SERVER=smtp.exemplo.com
SMTP_PORT=2525
SMTP_SECURITY=none
SENDER_NAME=Zelapac
SENDER_EMAIL=monitor@exemplo.com
RECIPIENT_EMAILS=analista@exemplo.com


# >>> Zelapac >>> (daqui para baixo: relatório diário ao CLIENTE) >>>
#
# O CLIENTE não recebe alertas: recebe UM relatório por dia dizendo quantas vezes o
# administrador atualizou o servidor e o total de pacotes (com sucesso e com falha).
# Atualizações automáticas não entram. Para ativar, preencha pelo menos um
# canal do cliente ([ClientTelegram] e/ou [ClientEmail]) com um bot/endereços DIFERENTES
# dos dos administradores. Sem nenhum canal de cliente, nada é enviado a ele.

# ----------------------------------------------------------------------------
#  [Report] — quando e o que vai no relatório
# ----------------------------------------------------------------------------
[Report]
# Nome que aparece no relatório: "O administrador <ADMIN_NAME> atualizou o servidor...".
# Em branco: "A equipe técnica atualizou o servidor...".
ADMIN_NAME=Maria Souza
# Horário (HH:MM, 24 h) e fuso em que o relatório sai. Padrões: 22:30 e America/Sao_Paulo.
# O fuso é um nome da base tz (ls /usr/share/zoneinfo). Ex.: America/Manaus, UTC.
REPORT_TIME=22:30
REPORT_TIMEZONE=America/Sao_Paulo
# Pendência antiga: se algum pacote espera instalação há MAIS de N dias, o relatório do dia
# lista todos os pendentes e sugere falar com o administrador (sem citar nomes), mesmo em dia
# sem nenhuma atualização. Repete todo dia até serem instalados. 0 = desativa. Padrão: 3.
PENDING_ALERT_DAYS=3
# true: envia relatório até em dia sem atualização e sem pendência antiga. Padrão: false.
SEND_EMPTY=false
# true: o relatório por e-mail traz a tabela de pacotes (nome e versões). Padrão: true.
PACKAGE_LIST=true
# Banco de histórico (SQLite). Padrão abaixo.
DB_FILE=/var/lib/zelapac/history.db

# ----------------------------------------------------------------------------
#  [ClientTelegram] — bot do CLIENTE (diferente do bot dos administradores)
# ----------------------------------------------------------------------------
[ClientTelegram]
BOT_TOKEN=987654321:AAFxExemploDeTokenDoBotDoCliente02
CHAT_IDS=-1009876543210
API_BASE=https://api.telegram.org

# ----------------------------------------------------------------------------
#  [ClientEmail] — e-mail do CLIENTE (mesmas chaves de [Email])
# ----------------------------------------------------------------------------
[ClientEmail]
SMTP_SERVER=smtp.exemplo.com
SMTP_PORT=2525
SMTP_SECURITY=none
#SMTP_USER=alerta@exemplo.com
#SMTP_PASS=sua-senha
SENDER_NAME=Zelapac
SENDER_EMAIL=monitor@exemplo.com
RECIPIENT_EMAILS=cliente@empresa.exemplo.com
```
