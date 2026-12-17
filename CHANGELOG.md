# Changelog

## 1.2.0

- **Lembrete de reinicialização pendente:** enquanto o servidor precisar reiniciar, o aviso se repete a cada
  `REBOOT_REMINDER_DAYS` dias (padrão: 1; `0` volta ao aviso único). O lembrete traz desde quando o reinício está
  pendente e sai sempre perto do mesmo horário, sem atrasar a cada checagem. Vale também para quem já usa o Zelapac,
  mesmo sem a chave no `zelapac.conf`.
- **Debian e Ubuntu:** o reinício pendente passa a ser detectado como no `needs-restarting -r` do RHEL: kernel,
  `libc6`, `systemd`, `dbus` e microcode instalados ou atualizados depois do boot. Antes, o Debian só avisava se o
  `unattended-upgrades` estivesse instalado. O `/var/run/reboot-required` continua valendo.
- **EL8, EL9 e EL10:** o `dnf-utils` (`needs-restarting`) passa a ser dependência obrigatória, e o log avisa se a
  consulta ao `needs-restarting` falhar (antes o Zelapac concluía, em silêncio, que não precisava reiniciar).

## 1.1.0

- **Edição legacy para o EL7** (CentOS 7, RHEL 7, Oracle Linux 7 e derivados): pacote `zelapac-1.1.0-1.el7.noarch.rpm`,
  com repositório próprio (`el7/`). Consulta o YUM pela API do Python 2 do sistema (respeita exclusões e *versionlock*,
  marca atualizações de segurança quando o repositório publica *updateinfo*), lê o histórico em `/var/lib/yum/history/`
  para o relatório ao cliente (o `yum-cron` não conta) e substitui o `dnf-monitor`, migrando a configuração.
- Saída em UTF-8 mesmo com locale C/POSIX: no Python 3.6 (EL7/EL8) linhas com acento se perdiam no journal.

## 1.0.0

Primeira versão. Reúne o APT Monitor Plus e o DNF Monitor Plus num só código, com repositório APT e DNF próprio
em https://zelapac.henrique.tec.br e migração automática da configuração, do estado e do histórico das versões antigas.
