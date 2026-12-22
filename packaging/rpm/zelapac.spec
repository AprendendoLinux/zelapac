# Compressão xz: legível por qualquer rpm do EL8 em diante.
%global _binary_payload w9.xzdio
# Sem .pyc/.pyo: o rpmbuild do EL7 compilaria tudo com o Python 2, e o Zelapac roda no Python 3.
%global __os_install_post %(echo '%{__os_install_post}' | sed -e 's!/usr/lib[^[:space:]]*/brp-python-bytecompile[[:space:]].*$!!g')

Name:           zelapac
Version:        @VERSION@
Release:        1%{?zelapac_el7:.el7}
Summary:        Zela pelos pacotes do servidor: alertas e relatório diário ao cliente
BuildArch:      noarch
License:        GPL-3.0-or-later
URL:            https://zelapac.henrique.tec.br

Requires:       python3 >= 3.6
Requires:       tzdata
%if 0%{?zelapac_el7}
# EL7 (legacy): a consulta ao YUM roda no Python 2 do sistema; needs-restarting vem do yum-utils.
Requires:       yum
Requires:       python2
Requires:       yum-utils
Requires:       iproute
%else
Requires:       python3-dnf
# needs-restarting: diz se o servidor precisa reiniciar. No EL8, EL9 e EL10 quem fornece o dnf-utils é o yum-utils.
Requires:       dnf-utils
Recommends:     iproute
%endif
Obsoletes:      dnf-monitor
Obsoletes:      dnf-monitor-plus
%if 0%{?zelapac_el7}
Provides:       zelapac-legacy = %{version}-%{release}
%endif

%description
Avisa os administradores, na hora, por Telegram e/ou e-mail quando há
atualizações pendentes, destacando kernel e segurança, e envia ao cliente um
relatório diário do que foi atualizado, além de avisar sobre pendências
antigas. Substitui o DNF Monitor e migra a configuração dele.
%if 0%{?zelapac_el7}

Edição legacy para o EL7 (CentOS 7, RHEL 7, Oracle Linux 7 e derivados), que usa o YUM.
%endif

%prep
%build

%install
cp -a %{_sourcedir}/root/. %{buildroot}/

%post
if [ "$1" -eq 1 ]; then
    sh %{_libexecdir}/zelapac/migrate.sh
fi
chmod 0600 %{_sysconfdir}/zelapac/zelapac.conf 2>/dev/null || :
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload >/dev/null 2>&1 || :
    if [ "$1" -eq 1 ]; then
        systemctl enable zelapac.service >/dev/null 2>&1 || :
    fi
    if /usr/bin/python3 %{_libexecdir}/zelapac/main.py --check-config >/dev/null 2>&1; then
        if [ "$1" -eq 1 ]; then
            systemctl start zelapac.service >/dev/null 2>&1 || :
        else
            systemctl try-restart zelapac.service >/dev/null 2>&1 || :
        fi
    else
        echo "zelapac: configuração ainda não preenchida; o serviço NÃO foi iniciado." >&2
        echo "zelapac: edite /etc/zelapac/zelapac.conf, valide com 'sudo zelapac --check-config'," >&2
        echo "zelapac: teste com 'sudo zelapac --test-notify' e inicie com 'sudo systemctl restart zelapac'." >&2
    fi
fi
exit 0

%preun
if [ "$1" -eq 0 ] && [ -d /run/systemd/system ]; then
    systemctl stop zelapac.service >/dev/null 2>&1 || :
    systemctl disable zelapac.service >/dev/null 2>&1 || :
fi
exit 0

%postun
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload >/dev/null 2>&1 || :
fi
if [ "$1" -eq 0 ]; then
    rm -rf %{_localstatedir}/lib/zelapac
    rm -f %{_localstatedir}/log/zelapac.log %{_localstatedir}/log/zelapac.log-*
fi
exit 0

%posttrans
rmdir /opt/dnf-monitor 2>/dev/null || :

%files
%{_libexecdir}/zelapac
%{_sbindir}/zelapac
/usr/lib/systemd/system/zelapac.service
%dir %{_sysconfdir}/zelapac
%config(noreplace) %attr(0600,root,root) %{_sysconfdir}/zelapac/zelapac.conf
%config(noreplace) %{_sysconfdir}/logrotate.d/zelapac
%dir %attr(0750,root,root) %{_localstatedir}/lib/zelapac
%{_mandir}/man8/zelapac.8*
%{_docdir}/zelapac

%changelog
* Tue Dec 22 2026 Henrique Fagundes <henrique@henrique.tec.br> - @VERSION@-1
- E-mail de alerta orienta a falar com o Analista de Infraestrutura, sem ensinar a atualizar.

* Sat Dec 19 2026 Henrique Fagundes <henrique@henrique.tec.br> - 1.2.1-1
- Correção da detecção de reinício pendente no Debian e no Ubuntu (sem mudança na família RHEL).
- systemctl reload corrigido no EL8 (systemd anterior ao 252).

* Thu Dec 17 2026 Henrique Fagundes <henrique@henrique.tec.br> - 1.2.0-1
- Lembrete de reinicialização pendente (REBOOT_REMINDER_DAYS, padrão 1 dia).
- Debian e Ubuntu: reinício detectado também por kernel, libc6, systemd, dbus e microcode atualizados depois do boot.
- EL8 a EL10: dnf-utils (needs-restarting) passa a ser dependência obrigatória.

* Wed Dec 16 2026 Henrique Fagundes <henrique@henrique.tec.br> - 1.1.0-1
- Edição legacy para o EL7 (YUM) e saída em UTF-8 com locale C.

* Wed Dec 16 2026 Henrique Fagundes <henrique@henrique.tec.br> - 1.0.0-1
- Primeira versão do Zelapac: APT Monitor Plus e DNF Monitor Plus num só projeto.
