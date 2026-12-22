"""Testes unitários (somente biblioteca padrão): python3 -m unittest discover -s tests -v"""

import base64
import calendar
import gzip
import http.server
import io
import json
import logging
import os
import re
import socketserver
import sys
import tempfile
import threading
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from facade import Facade  # noqa: E402

am = Facade("zelapac_apt")

TOKEN = "123456789:AAEhBP0av28dEXAMPLEexampleTOKEN_xyz12"


def write_conf(directory, body):
    path = os.path.join(directory, "zelapac.conf")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    return path


def upd(name, new="2", old="1", sec=False):
    return am.Update(name, old, new, sec)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def conf(self, body):
        return am.load_config(write_conf(self.tmp.name, body))

    def test_inline_comment_and_percent_password(self):
        cfg = self.conf("[Email]\nSMTP_SERVER=mail.example.com\nSMTP_PORT=587 # STARTTLS\n"
                        "SMTP_USER=u@example.com\nSMTP_PASS=pa%ss%d\nRECIPIENT_EMAILS=a@example.com, b@example.com\n")
        self.assertEqual(cfg.email["port"], 587)
        self.assertEqual(cfg.email["password"], "pa%ss%d")
        self.assertEqual(cfg.email["recipients"], ["a@example.com", "b@example.com"])
        self.assertEqual(cfg.email["sender_email"], "u@example.com")

    def test_token_with_and_without_bot_prefix(self):
        for raw in (TOKEN, "bot" + TOKEN):
            cfg = self.conf("[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1, 2\n" % raw)
            self.assertEqual(cfg.bot_token, TOKEN)
            self.assertEqual(cfg.chat_ids, ["1", "2"])

    def test_placeholders_are_disabled_and_no_channel_is_fatal(self):
        with self.assertRaises(am.ConfigProblem):
            self.conf("[Telegram]\nBOT_TOKEN=seu_bot_token_aqui\nCHAT_IDS=12345678\n"
                      "[Email]\nSMTP_SERVER=smtp.seuservidor.com\nRECIPIENT_EMAILS=admin@seuservidor.com\n")

    def test_telegram_only_is_valid(self):
        cfg = self.conf("[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n[Email]\nSMTP_SERVER=\n" % TOKEN)
        self.assertEqual(cfg.channels(), ["telegram"])

    def test_defaults(self):
        cfg = self.conf("[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n" % TOKEN)
        self.assertEqual(cfg.interval_seconds, 4 * 3600)
        self.assertEqual(cfg.reminder_days, 0)
        self.assertFalse(cfg.notify_on_clear)

    def test_invalid_values(self):
        for body in ("[Monitor]\nCHECK_INTERVAL_HOURS=abc\n", "[Monitor]\nCHECK_INTERVAL_HOURS=0\n",
                     "[Email]\nSMTP_SERVER=m.example.com\nSMTP_PORT=x\nRECIPIENT_EMAILS=a@b.com\nSENDER_EMAIL=a@b.com\n",
                     "[Email]\nSMTP_SERVER=m.example.com\nSMTP_SECURITY=foo\nRECIPIENT_EMAILS=a@b.com\nSENDER_EMAIL=a@b.com\n"):
            with self.assertRaises(am.ConfigProblem, msg=body):
                self.conf("[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n" % TOKEN + body)

    def test_missing_file(self):
        with self.assertRaises(am.ConfigProblem):
            am.load_config(os.path.join(self.tmp.name, "nope.conf"))


class RedactionTests(unittest.TestCase):
    def test_token_and_password_are_redacted(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.addFilter(am.REDACTOR)
        logger = logging.getLogger("redact-test")
        logger.addHandler(handler)
        logger.propagate = False
        am.REDACTOR.add("hunter2-secret")
        logger.error("erro em https://api.telegram.org/bot%s/sendMessage: %s", TOKEN, "senha hunter2-secret")
        out = stream.getvalue()
        self.assertNotIn(TOKEN, out)
        self.assertNotIn("AAEhBP0av28d", out)
        self.assertNotIn("hunter2-secret", out)


class KernelTests(unittest.TestCase):
    def test_kernel_detection(self):
        yes = ["linux-image-6.1.0-13-amd64", "linux-image-amd64", "linux-image-generic", "linux-generic",
               "linux-generic-hwe-22.04", "linux-signed-image-6.8.0-1", "linux-aws", "raspberrypi-kernel",
               "linux-virtual", "linux-image-unsigned-5.15.0-1"]
        no = ["linux-headers-6.1.0-13-amd64", "linux-firmware", "linux-modules-extra-6.8", "linux-aws-headers-5.15",
              "linux-libc-dev", "curl", "linux-base", "linux-image-6.1-dbg"]
        for name in yes:
            self.assertTrue(am.is_kernel_package(name), name)
        for name in no:
            self.assertFalse(am.is_kernel_package(name), name)


class DecideTests(unittest.TestCase):
    def test_flow(self):
        state = am.State(None)
        a, b = upd("a"), upd("b")
        self.assertEqual(am.decide(state, [], 0), "sync")           # primeira avaliação, nada pendente
        state.packages = set()
        self.assertIsNone(am.decide(state, [], 0))
        self.assertEqual(am.decide(state, [a], 0), "new")
        state.packages = am.package_keys([a])
        self.assertIsNone(am.decide(state, [a], 10))                # nada novo
        self.assertEqual(am.decide(state, [a, b], 10), "new")       # surgiu pacote
        self.assertEqual(am.decide(state, [upd("a", "3")], 10), "new")  # nova versão
        state.packages = am.package_keys([a, b])
        self.assertEqual(am.decide(state, [a], 10), "sync")         # admin instalou parte: sem alerta
        self.assertEqual(am.decide(state, [], 10), "cleared")

    def test_same_count_different_packages_alerts(self):
        # bug da v1.0: contagem igual (1 -> 1) escondia um pacote novo
        state = am.State(None)
        state.packages = am.package_keys([upd("a")])
        self.assertEqual(am.decide(state, [upd("b")], 0), "new")

    def test_reminder(self):
        state = am.State(None)
        state.packages = am.package_keys([upd("a")])
        state.last_notified = 1000
        self.assertIsNone(am.decide(state, [upd("a")], 1000 + 86400, reminder_days=0))
        self.assertIsNone(am.decide(state, [upd("a")], 1000 + 86399, reminder_days=1))
        self.assertEqual(am.decide(state, [upd("a")], 1000 + 86400, reminder_days=1), "reminder")


class StateTests(unittest.TestCase):
    def test_roundtrip_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "state.json")
            st = am.State(path)
            st.packages = {"a=1"}
            st.last_notified = 5.0
            st.reboot_notified = True
            st.save()
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
            loaded = am.State(path).load()
            self.assertEqual((loaded.packages, loaded.last_notified, loaded.reboot_notified), ({"a=1"}, 5.0, True))
            with open(path, "w") as handle:
                handle.write("{lixo")
            self.assertIsNone(am.State(path).load().packages)


class FakeNotifier(object):
    name = "fake"

    def __init__(self, ok=True):
        self.ok = ok
        self.alerts = []

    def send(self, alert):
        self.alerts.append(alert)
        return self.ok


class MonitorTests(unittest.TestCase):
    def make(self, updates, notifier=None, reboot=(False, []), **cfg_over):
        cfg = am.Config()
        cfg.update_cache = False
        for key, value in cfg_over.items():
            setattr(cfg, key, value)
        self.notifier = notifier or FakeNotifier()
        self.updates = updates
        self.reboot = reboot
        self.now = 1000.0
        self.state = am.State(None)
        return am.Monitor(cfg, [self.notifier], self.state, collector=lambda _u: self.updates, hostname="srv",
                          ips_func=lambda: "10.0.0.1", reboot_func=lambda: self.reboot,
                          clock=lambda: self.now, persist=False)

    def test_alert_once_per_batch(self):
        mon = self.make([upd("a"), upd("b")])
        mon.run_cycle()
        mon.run_cycle()
        self.assertEqual(len(self.notifier.alerts), 1)
        self.assertEqual(self.notifier.alerts[0].kind, "new")

    def test_apt_failure_does_not_reset_state(self):
        mon = self.make([upd("a")])
        mon.run_cycle()
        self.updates = None                      # apt falhou
        self.assertFalse(mon.run_cycle())
        self.updates = [upd("a")]
        mon.run_cycle()
        self.assertEqual(len(self.notifier.alerts), 1)   # v1.0 reenviaria aqui

    def test_failed_delivery_is_retried(self):
        mon = self.make([upd("a")], notifier=FakeNotifier(ok=False))
        self.assertFalse(mon.run_cycle())
        self.assertIsNone(self.state.packages)
        self.notifier.ok = True
        self.assertTrue(mon.run_cycle())
        self.assertEqual(len(self.notifier.alerts), 2)
        self.assertIsNotNone(self.state.packages)
        mon.run_cycle()
        self.assertEqual(len(self.notifier.alerts), 2)

    def test_restart_with_persisted_state_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            first = self.make([upd("a")])
            first.state = am.State(path)
            first.persist = True
            first.run_cycle()
            second = self.make([upd("a")])
            second.state = am.State(path).load()
            second.run_cycle()
            self.assertEqual(len(self.notifier.alerts), 0)

    def test_cleared_notification_optional(self):
        mon = self.make([upd("a")])
        mon.run_cycle()
        self.updates = []
        mon.run_cycle()
        self.assertEqual([a.kind for a in self.notifier.alerts], ["new"])
        mon = self.make([upd("a")], notify_on_clear=True)
        mon.run_cycle()
        self.updates = []
        mon.run_cycle()
        self.assertEqual([a.kind for a in self.notifier.alerts], ["new", "cleared"])

    def test_reminder_flow(self):
        mon = self.make([upd("a")], reminder_days=1)
        mon.run_cycle()
        self.now += 3600
        mon.run_cycle()
        self.now += 86400
        mon.run_cycle()
        self.assertEqual([a.kind for a in self.notifier.alerts], ["new", "reminder"])

    def test_reboot_required_alert_once(self):
        mon = self.make([], reboot=(True, ["linux-image-6.1"]))
        mon.run_cycle()
        mon.run_cycle()
        self.assertEqual([a.kind for a in self.notifier.alerts], ["reboot"])
        self.reboot = (False, [])
        mon.run_cycle()
        self.reboot = (True, [])
        mon.run_cycle()                           # novo reboot-required depois de reiniciar: avisa de novo
        self.assertEqual(len(self.notifier.alerts), 2)

    def test_reboot_note_included_in_update_alert(self):
        mon = self.make([upd("a")], reboot=(True, []))
        mon.run_cycle()
        self.assertEqual([a.kind for a in self.notifier.alerts], ["new"])
        self.assertTrue(self.notifier.alerts[0].reboot)


class MessageTests(unittest.TestCase):
    def test_kernel_is_critical_and_html_escaped(self):
        alert = am.Alert("new", "srv<script>", "10.0.0.1", [upd("linux-image-amd64"), upd("a&b", sec=True)], True, ["x<y"])
        self.assertTrue(alert.critical)
        text = alert.telegram_text()
        self.assertIn("CRÍTICO", text)
        self.assertIn("srv&lt;script&gt;", text)
        self.assertNotIn("<script>", text)
        self.assertIn("a&amp;b", alert.email_html())
        self.assertNotIn("<script>", alert.email_html())
        self.assertIn("segurança", alert.email_text())

    def test_headers_and_firmware_not_critical(self):
        alert = am.Alert("new", "srv", "ip", [upd("linux-firmware"), upd("linux-headers-6.1")])
        self.assertFalse(alert.critical)
        self.assertIn("Alerta de Atualização", alert.title)

    def test_security_title_and_truncation(self):
        updates = [upd("p%d" % i, sec=(i == 0)) for i in range(8)]
        alert = am.Alert("new", "srv", "ip", updates)
        self.assertIn("segurança", alert.title)
        self.assertIn("(1 de segurança)", alert.summary_line())
        self.assertTrue(alert.telegram_text().rstrip().endswith("..."))


# ---- Telegram contra um servidor HTTP local -----------------------------

class TelegramHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self.server.requests.append((self.path, body))
        code, payload = self.server.responses.pop(0) if self.server.responses else (200, {"ok": True})
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.server = http.server.HTTPServer(("127.0.0.1", 0), TelegramHandler)
        self.server.requests, self.server.responses = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.sleeps = []
        self.alert = am.Alert("new", "srv", "10.0.0.1", [upd("a")])

    def notifier(self, chats=("1", "2")):
        return am.TelegramNotifier(TOKEN, list(chats), self.base, sleep=self.sleeps.append)

    def test_success_uses_bot_prefix_and_html(self):
        self.assertTrue(self.notifier().send(self.alert))
        path, body = self.server.requests[0]
        self.assertEqual(path, "/bot%s/sendMessage" % TOKEN)
        self.assertEqual(body["parse_mode"], "HTML")
        self.assertEqual([r[1]["chat_id"] for r in self.server.requests], ["1", "2"])

    def test_retry_after_429_then_ok(self):
        self.server.responses = [(429, {"ok": False, "description": "Too Many", "parameters": {"retry_after": 3}})]
        self.assertTrue(self.notifier(["1"]).send(self.alert))
        self.assertEqual(self.sleeps, [3])
        self.assertEqual(len(self.server.requests), 2)

    def test_permanent_error_no_retry_and_no_token_in_log(self):
        self.server.responses = [(400, {"ok": False, "description": "chat not found"})] * 5
        am.REDACTOR.add(TOKEN)
        with self.assertLogs("zelapac", level="ERROR") as logs:
            ok = self.notifier(["1"]).send(self.alert)
        self.assertFalse(ok)
        self.assertEqual(len(self.server.requests), 1)
        self.assertIn("chat not found", "\n".join(logs.output))
        for record in logs.records:
            self.assertNotIn(TOKEN, record.getMessage())

    def test_one_bad_chat_does_not_block_other(self):
        self.server.responses = [(400, {"ok": False, "description": "bad"})]
        self.assertTrue(self.notifier().send(self.alert))

    def test_unreachable_server_gives_up(self):
        self.server.shutdown()
        notifier = am.TelegramNotifier(TOKEN, ["1"], self.base, sleep=self.sleeps.append)
        notifier.TIMEOUT = 2
        self.assertFalse(notifier.send(self.alert))
        self.assertEqual(len(self.sleeps), 2)       # 3 tentativas -> 2 esperas


# ---- SMTP falso ----------------------------------------------------------

class SMTPHandler(socketserver.StreamRequestHandler):
    def reply(self, line):
        self.wfile.write((line + "\r\n").encode())

    def handle(self):
        srv = self.server
        self.reply("220 fake ESMTP")
        while True:
            line = self.rfile.readline().decode().rstrip("\r\n")
            if not line:
                return
            cmd = line.split(" ")[0].upper()
            if cmd == "EHLO":
                self.wfile.write(b"250-fake\r\n250-AUTH PLAIN\r\n250 8BITMIME\r\n")
            elif cmd == "AUTH":
                srv.auth.append(base64.b64decode(line.split(" ")[2]).decode())
                self.reply("235 ok")
            elif cmd == "MAIL":
                self.reply("250 ok")
            elif cmd == "RCPT":
                rcpt = line.split("<")[1].split(">")[0]
                if rcpt.startswith("bad"):
                    self.reply("550 no such user")
                else:
                    srv.rcpts.append(rcpt)
                    self.reply("250 ok")
            elif cmd == "DATA":
                self.reply("354 go")
                data = []
                while True:
                    row = self.rfile.readline().decode()
                    if row == ".\r\n":
                        break
                    data.append(row)
                srv.messages.append("".join(data))
                self.reply("250 queued")
            elif cmd == "QUIT":
                self.reply("221 bye")
                return
            else:
                self.reply("250 ok")


class EmailTests(unittest.TestCase):
    def setUp(self):
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), SMTPHandler)
        self.server.daemon_threads = True
        self.server.auth, self.server.rcpts, self.server.messages = [], [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.alert = am.Alert("new", "srv", "10.0.0.1", [upd("linux-image-amd64")])

    def settings(self, **over):
        s = {"server": "127.0.0.1", "port": self.server.server_address[1], "security": "none",
             "user": "u", "password": "p%w", "sender_name": "Monitor ção", "sender_email": "a@example.com",
             "recipients": ["x@example.com", "bad@example.com", "y@example.com"]}
        s.update(over)
        return s

    def test_individual_delivery_and_resilience(self):
        ok = am.EmailNotifier(self.settings()).send(self.alert)
        self.assertTrue(ok)
        self.assertEqual(self.server.rcpts, ["x@example.com", "y@example.com"])   # 'bad' falhou, os outros foram
        self.assertEqual(self.server.auth, ["\x00u\x00p%w"])
        msg = self.server.messages[0]
        for header in ("Date:", "Message-ID:", "Subject:", "Content-Type: multipart/alternative"):
            self.assertIn(header, msg)
        self.assertIn("text/plain", msg)
        self.assertIn("text/html", msg)

    def test_all_recipients_fail(self):
        self.assertFalse(am.EmailNotifier(self.settings(recipients=["bad@example.com"])).send(self.alert))

    def test_refuses_credentials_without_tls_in_auto_mode(self):
        with self.assertLogs("zelapac", level="ERROR") as logs:
            ok = am.EmailNotifier(self.settings(security="auto")).send(self.alert)
        self.assertFalse(ok)
        self.assertIn("STARTTLS", "\n".join(logs.output))
        self.assertEqual(self.server.auth, [])

    def test_auto_without_credentials_allowed_for_local_relay(self):
        self.assertTrue(am.EmailNotifier(self.settings(security="auto", user="", recipients=["x@example.com"])).send(self.alert))
        self.assertEqual(self.server.auth, [])

    def test_connection_refused(self):
        self.server.shutdown()
        self.server.server_close()
        self.assertFalse(am.EmailNotifier(self.settings()).send(self.alert))


class CLITests(unittest.TestCase):
    def test_check_config_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = write_conf(tmp, "[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n[Monitor]\nLOG_FILE=\n" % TOKEN)
            self.assertEqual(am.main(["-c", good, "--check-config"]), 0)
            bad = write_conf(tmp, "[Telegram]\nBOT_TOKEN=seu_bot_token_aqui\nCHAT_IDS=1\n")
            self.assertEqual(am.main(["-c", bad, "--check-config"]), am.EX_CONFIG)
            self.assertEqual(am.main(["-c", os.path.join(tmp, "nao-existe"), "--check-config"]), am.EX_CONFIG)


# --------------------------------------------------------------------------
# v1.2: histórico de atualizações e relatório diário ao cliente
# --------------------------------------------------------------------------

HISTORY_SAMPLE = """Start-Date: 2026-11-24  10:00:00
Commandline: apt upgrade
Requested-By: henrique (1000)
Upgrade: libc6:amd64 (2.36-9, 2.36-10), openssl:amd64 (3.0.1, 3.0.2), linux-image-amd64:amd64 (6.1.1, 6.1.2, automatic)
End-Date: 2026-11-24  10:05:00

Start-Date: 2026-11-24  11:00:00
Commandline: apt install htop
Install: htop:amd64 (3.2.2-2)
End-Date: 2026-11-24  11:00:09

Start-Date: 2026-11-24  06:00:00
Commandline: /usr/bin/unattended-upgrade
Upgrade: tzdata:all (2024a, 2024b)
End-Date: 2026-11-24  06:00:30
"""


def epoch_utc(*parts):
    return calendar.timegm(parts)


def local_epoch(text):
    """Interpreta 'AAAA-MM-DD HH:MM:SS' no fuso do sistema (como o apt grava o history.log)."""
    import time as _time
    return _time.mktime(_time.strptime(text, "%Y-%m-%d %H:%M:%S"))


class TimeTests(unittest.TestCase):
    TZ = "America/Sao_Paulo"      # UTC-3, sem horário de verão

    def test_report_due_and_day(self):
        before = epoch_utc(2026, 11, 25, 1, 29, 0)      # 22:29 em São Paulo (dia 24)
        after = epoch_utc(2026, 11, 25, 1, 30, 0)       # 22:30 em São Paulo
        self.assertFalse(am.report_due(before, self.TZ, (22, 30)))
        self.assertTrue(am.report_due(after, self.TZ, (22, 30)))
        self.assertEqual(am.local_day(after, self.TZ), "2026-11-24")
        self.assertEqual(am.local_day(epoch_utc(2026, 11, 25, 3, 0, 0), self.TZ), "2026-11-25")

    def test_next_report(self):
        now = epoch_utc(2026, 11, 24, 12, 0, 0)         # 09:00 em São Paulo
        self.assertEqual(am.next_report_ts(now, self.TZ, (22, 30)), epoch_utc(2026, 11, 25, 1, 30, 0))
        late = epoch_utc(2026, 11, 25, 1, 31, 0)        # já passou das 22:30
        self.assertEqual(am.next_report_ts(late, self.TZ, (22, 30)), epoch_utc(2026, 11, 26, 1, 30, 0))

    def test_timezone_context_restores_environment(self):
        before = os.environ.get("TZ")
        am.local_format(0, self.TZ, "%H")
        self.assertEqual(os.environ.get("TZ"), before)


class _null(object):
    """Contexto vazio (unittest.assertNoLogs só existe no Python 3.10+)."""
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ReportConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def conf(self, extra=""):
        return am.load_config(write_conf(self.tmp.name, "[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n%s" % (TOKEN, extra)))

    def test_defaults(self):
        cfg = self.conf()
        self.assertEqual(cfg.report_time, (22, 30))
        self.assertEqual(cfg.report_tz, "America/Sao_Paulo")
        self.assertEqual(cfg.admin_name, "")
        self.assertFalse(cfg.report_send_empty)
        self.assertEqual(cfg.client_channels(), [])
        self.assertEqual(cfg.channels(), ["telegram"])

    def test_client_channels_and_report_options(self):
        cfg = self.conf("[Report]\nADMIN_NAME=Henrique Fagundes\nREPORT_TIME=7:05\nREPORT_TIMEZONE=UTC\n"
                        "[ClientTelegram]\nBOT_TOKEN=%s\nCHAT_IDS=99\n"
                        "[ClientEmail]\nSMTP_SERVER=mail.example.com\nSENDER_EMAIL=r@example.com\n"
                        "RECIPIENT_EMAILS=cliente@example.com\n" % TOKEN.replace("123456789", "987654321"))
        self.assertEqual(cfg.admin_name, "Henrique Fagundes")
        self.assertEqual(cfg.report_time, (7, 5))
        self.assertEqual(cfg.report_tz, "UTC")
        self.assertEqual(cfg.client_channels(), ["telegram", "email"])
        self.assertEqual(cfg.client_chat_ids, ["99"])
        self.assertEqual(cfg.client_email["recipients"], ["cliente@example.com"])

    def test_client_placeholders_disable_client_channels(self):
        cfg = self.conf("[ClientTelegram]\nBOT_TOKEN=seu_bot_token_aqui\nCHAT_IDS=1\n"
                        "[ClientEmail]\nSMTP_SERVER=smtp.seuservidor.com\nRECIPIENT_EMAILS=a@seuservidor.com\n")
        self.assertEqual(cfg.client_channels(), [])

    def test_repeated_sections_are_merged_instead_of_rejected(self):
        # Caso real: o .conf migrado já traz '[Report]' vazio; o administrador cola outro '[Report]' preenchido.
        cfg = self.conf("[Report]\n#ADMIN_NAME=\n[Monitor]\nCHECK_INTERVAL_HOURS=2\n"
                        "[Report]\nADMIN_NAME=Ana\nREPORT_TIME=07:15\n"
                        "[ClientTelegram]\n[ClientTelegram]\nBOT_TOKEN=%s\nCHAT_IDS=9\n" % TOKEN)
        self.assertEqual(cfg.admin_name, "Ana")
        self.assertEqual(cfg.report_time, (7, 15))
        self.assertEqual(cfg.interval_hours, 2.0)
        self.assertEqual(cfg.client_channels(), ["telegram"])

    def test_empty_client_sections_are_silent(self):
        with self.assertNoLogs("zelapac", level="WARNING") if hasattr(self, "assertNoLogs") else _null():
            cfg = self.conf("[Report]\n#ADMIN_NAME=x\n[ClientTelegram]\n#BOT_TOKEN=x\n[ClientEmail]\n#SMTP_SERVER=x\n")
        self.assertEqual(cfg.client_channels(), [])

    def test_client_alone_is_not_enough(self):
        with self.assertRaises(am.ConfigProblem):
            am.load_config(write_conf(self.tmp.name, "[ClientTelegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n" % TOKEN))

    def test_invalid_time_and_timezone(self):
        for bad in ("REPORT_TIME=25:00", "REPORT_TIME=22h30", "REPORT_TIME=22:60",
                    "REPORT_TIMEZONE=Marte/Olympus", "REPORT_TIMEZONE=../etc/passwd"):
            with self.assertRaises(am.ConfigProblem, msg=bad):
                self.conf("[Report]\n%s\n" % bad)

    def test_client_secrets_are_redacted(self):
        secret = "987654321:AAEhBP0av28dEXAMPLEexampleTOKEN_abc"
        self.conf("[ClientTelegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n" % secret)
        self.assertNotIn(secret, am.REDACTOR.redact("falha em " + secret))


class HistoryParseTests(unittest.TestCase):
    def test_only_upgrades_are_kept_and_automatic_is_flagged(self):
        entries = am.parse_history(HISTORY_SAMPLE)
        self.assertEqual(len(entries), 2)           # o "apt install htop" não é atualização
        manual, auto = sorted(entries, key=lambda e: e.automatic)
        self.assertFalse(manual.automatic)
        self.assertTrue(auto.automatic)
        self.assertEqual(manual.requested_by, "henrique (1000)")
        self.assertEqual([u[0] for u in manual.upgrades], ["libc6:amd64", "openssl:amd64", "linux-image-amd64:amd64"])
        self.assertEqual(manual.upgrades[0][1:], ("2.36-9", "2.36-10"))
        self.assertEqual(manual.upgrades[2][1:], ("6.1.1", "6.1.2"))     # ", automatic" ignorado
        self.assertEqual(manual.end_ts - manual.start_ts, 300)

    def test_garbage_and_missing_end_date(self):
        self.assertEqual(am.parse_history(""), [])
        self.assertEqual(am.parse_history("lixo\n\nStart-Date: ontem\nUpgrade: a:amd64 (1, 2)\n"), [])
        entry = am.parse_history("Start-Date: 2026-11-24  10:00:00\nCommandline: apt upgrade\n"
                                 "Upgrade: a:amd64 (1, 2)\n")[0]
        self.assertIsNone(entry.end_ts)

    def test_short_name(self):
        self.assertEqual(am.short_name("libc6:amd64"), "libc6")
        self.assertEqual(am.short_name("tzdata"), "tzdata")


class VerifierTests(unittest.TestCase):
    def test_dpkg_log_decides_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "dpkg.log")
            with open(path, "w") as handle:
                handle.write("2026-11-24 10:02:00 status installed libc6:amd64 2.36-10\n"
                             "2026-11-24 10:02:01 status half-configured openssl:amd64 3.0.2\n"
                             "2026-11-20 09:00:00 status installed velho:amd64 1.0\n")
            verify = am.Verifier(dpkg_logs=(path,))
            verify._query = lambda name, version: False   # sem dpkg-query real
            start = local_epoch("2026-11-24 10:00:00")
            self.assertTrue(verify("libc6:amd64", "2.36-10", start))
            self.assertFalse(verify("openssl:amd64", "3.0.2", start))    # não chegou a 'installed'
            self.assertFalse(verify("velho:amd64", "1.0", start))        # registro anterior à execução


class VerifierArchitectureTests(unittest.TestCase):
    """Pacotes 'Architecture: all': history.log diz pacote:amd64, dpkg.log diz pacote:all (bug real, achado no Docker)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "dpkg.log")
        with open(self.path, "w") as handle:
            handle.write("2026-11-24 10:02:00 status installed tzdata:all 2024b-0\n"
                         "2026-11-24 10:02:01 status installed libc6:i386 2.36-10\n")
        self.start = local_epoch("2026-11-24 10:00:00")

    def verifier(self):
        verify = am.Verifier(dpkg_logs=(self.path,))
        verify._query = lambda name, version: False
        return verify

    def test_all_architecture_package_is_a_success(self):
        verify = self.verifier()
        self.assertTrue(verify("tzdata:amd64", "2024b-0", self.start))        # nome do apt, arquitetura do dpkg
        self.assertTrue(verify("tzdata:all", "2024b-0", self.start))          # e o exato continua valendo
        self.assertTrue(verify("libc6:i386", "2.36-10", self.start))

    def test_wrong_version_or_unknown_package_is_still_a_failure(self):
        verify = self.verifier()
        self.assertFalse(verify("tzdata:amd64", "2025a-0", self.start))
        self.assertFalse(verify("naoexiste:amd64", "1.0", self.start))

    def test_dpkg_query_retries_without_architecture_and_compares_versions(self):
        calls = []

        def fake_output(cmd, **kwargs):
            calls.append(cmd[-1])
            if cmd[-1] == "pall:amd64":
                raise subprocess_error()
            return "installed 2.5\n"

        def subprocess_error():
            return am.subprocess.CalledProcessError(1, "dpkg-query")

        real_output, real_call = am.subprocess.check_output, am.subprocess.call
        am.subprocess.check_output = fake_output
        am.subprocess.call = lambda cmd, **kwargs: 0 if cmd[2] == "2.5" and cmd[4] == "2.0" else 1
        try:
            self.assertTrue(am.Verifier._query("pall:amd64", "2.0"))           # 2.5 >= 2.0, achado sem a arquitetura
            self.assertEqual(calls, ["pall:amd64", "pall"])
        finally:
            am.subprocess.check_output, am.subprocess.call = real_output, real_call

    def test_dpkg_query_not_installed_is_a_failure(self):
        real_output = am.subprocess.check_output
        am.subprocess.check_output = lambda cmd, **kwargs: "config-files 1.0\n"
        try:
            self.assertFalse(am.Verifier._query("pall:amd64", "1.0"))
        finally:
            am.subprocess.check_output = real_output


class HistoryDBTests(unittest.TestCase):
    def entry(self, start=1000, cmd="apt upgrade"):
        return am.HistoryEntry(start, start + 60, cmd, "", False, "", [])

    def test_add_is_idempotent_and_counts(self):
        db = am.HistoryDB(":memory:", since_ts=0)
        results = [am.PackageResult("a:amd64", "1", "2", True), am.PackageResult("b:amd64", "1", "2", False)]
        run_id = db.add_run(self.entry(), results)
        self.assertIsNotNone(run_id)
        self.assertIsNone(db.add_run(self.entry(), results))
        self.assertTrue(db.has_run(1000, "apt upgrade"))
        run = db.unreported_runs()[0]
        self.assertEqual((run.ok, run.failed), (1, 1))
        self.assertEqual([p.ok for p in run.packages], [False, True])    # falhas primeiro

    def test_flags_and_channels(self):
        db = am.HistoryDB(":memory:", since_ts=0)
        run_id = db.add_run(self.entry(), [am.PackageResult("a", "1", "2", True)])
        self.assertEqual(len(db.unreported_runs()), 1)
        db.mark_reported([run_id], "2026-11-24")
        self.assertEqual(db.unreported_runs(), [])
        db.mark_channel_done("2026-11-24", "telegram", 5)
        self.assertEqual(db.channels_done("2026-11-24"), {"telegram"})
        self.assertEqual(db.channels_done("2026-11-25"), set())

    def test_since_ts_is_fixed_at_creation_and_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "h.db")
            first = am.HistoryDB(path, clock=lambda: 777.0)
            first.close()
            second = am.HistoryDB(path, clock=lambda: 9999.0)
            self.assertEqual(second.since_ts, 777.0)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            second.close()


class ReportFlowTests(unittest.TestCase):
    TZ = "America/Sao_Paulo"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.history_log = os.path.join(self.tmp.name, "history.log")
        self.admin = FakeNotifier()
        self.client = FakeNotifier()
        self.client.name = "cliente"
        self.now = epoch_utc(2026, 11, 24, 21, 0, 0)        # 18:00 em São Paulo
        self.verified = {}
        cfg = am.Config()
        cfg.report_tz = self.TZ
        cfg.admin_name = "Henrique Fagundes"
        self.cfg = cfg
        self.db = am.HistoryDB(":memory:", since_ts=0)
        self.mon = am.Monitor(cfg, [self.admin], am.State(None), hostname="srv", ips_func=lambda: "10.0.0.1",
                              reboot_func=lambda: (False, []), clock=lambda: self.now, persist=True,
                              client_notifiers=[self.client], history=self.db, history_log=self.history_log,
                              verifier_factory=lambda: (lambda name, ver, start: self.verified.get(name, True)))

    def write_history(self, text):
        with open(self.history_log, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.utime(self.history_log, (self.now - 3600, self.now - 3600))   # arquivo "velho": nada em andamento

    def entry_text(self, start, pkgs, end=True):
        body = "Start-Date: %s\nCommandline: apt upgrade\nUpgrade: %s\n" % (
            start, ", ".join("%s:amd64 (1, 2)" % p for p in pkgs))
        return body + ("End-Date: %s\n\n" % start if end else "\n")

    def test_run_is_recorded_once_with_failures_and_nobody_is_notified(self):
        self.verified["quebrado:amd64"] = False
        self.write_history(self.entry_text("2026-11-24 17:00:00", ["bom", "quebrado"]))
        self.assertTrue(self.mon.process_runs())
        self.mon.process_runs()
        runs = self.db.unreported_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual((runs[0].ok, runs[0].failed), (1, 1))
        self.assertEqual(self.admin.alerts, [])              # administrador NÃO recebe aviso de "concluído"
        self.assertEqual(self.client.alerts, [])             # e o cliente só recebe no horário do relatório

    def test_automatic_runs_are_ignored(self):
        self.write_history(HISTORY_SAMPLE.replace("2026-11-24  10", "2026-11-24  17"))
        self.mon.process_runs()
        self.assertEqual(len(self.db.unreported_runs()), 1)  # só a do administrador, não a do unattended-upgrades

    def test_old_history_is_not_replayed(self):
        self.db = am.HistoryDB(":memory:", since_ts=self.now)    # banco "nasceu" agora
        self.mon.history = self.db
        self.write_history(self.entry_text("2026-11-20 10:00:00", ["a"]))
        self.mon.process_runs()
        self.assertEqual(self.db.unreported_runs(), [])

    def test_in_progress_entry_is_deferred_then_recorded(self):
        self.write_history(self.entry_text("2026-11-24 17:59:00", ["a"], end=False))
        os.utime(self.history_log, (self.now - 10, self.now - 10))       # arquivo mexido há 10 s
        self.mon.process_runs()
        self.assertEqual(self.db.unreported_runs(), [])
        self.now += 3600                                                   # passou da tolerância
        self.mon.process_runs()
        self.assertEqual(len(self.db.unreported_runs()), 1)

    def test_rotated_gzip_history_is_read_and_not_duplicated(self):
        with gzip.open(self.history_log + ".1.gz", "wt", encoding="utf-8") as handle:
            handle.write(self.entry_text("2026-11-24 16:00:00", ["antigo"]))
        self.write_history(self.entry_text("2026-11-24 17:00:00", ["novo"]))
        self.mon.process_runs()
        self.assertEqual(len(self.db.unreported_runs()), 2)
        self.write_history(self.entry_text("2026-11-24 17:00:00", ["novo"]))   # mtime muda, nada novo
        self.mon.process_runs()
        self.assertEqual(len(self.db.unreported_runs()), 2)

    def test_corrupt_gzip_is_ignored(self):
        with open(self.history_log + ".1.gz", "wb") as handle:
            handle.write(b"isto nao e gzip")
        self.write_history(self.entry_text("2026-11-24 17:00:00", ["novo"]))
        self.mon.process_runs()
        self.assertEqual(len(self.db.unreported_runs()), 1)

    def test_report_waits_for_time_and_is_sent_once_per_day(self):
        self.write_history(self.entry_text("2026-11-24 17:00:00", ["a", "b"]) +
                           self.entry_text("2026-11-24 18:00:00", ["c"]))
        self.mon.process_runs()
        self.mon.run_report()
        self.assertEqual(self.client.alerts, [])                           # 18:00: ainda não é 22:30
        self.now = epoch_utc(2026, 11, 25, 1, 30, 0)                       # 22:30
        self.mon.run_report()
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 1)
        report = self.client.alerts[0]
        self.assertEqual((len(report.runs), report.total, report.ok, report.failed), (2, 3, 3, 0))
        self.assertEqual(report.day, "2026-11-24")
        # uma atualização depois do relatório não gera segundo envio no mesmo dia
        self.write_history(self.entry_text("2026-11-24 22:45:00", ["d"]))
        self.now = epoch_utc(2026, 11, 25, 1, 50, 0)
        self.mon.process_runs()
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 1)
        # ...ela entra no relatório do dia seguinte
        self.now = epoch_utc(2026, 11, 26, 1, 30, 0)
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 2)
        self.assertEqual(self.client.alerts[1].day, "2026-11-25")
        self.assertEqual(self.client.alerts[1].total, 1)

    def test_empty_day_sends_nothing_and_is_not_reconsidered(self):
        self.now = epoch_utc(2026, 11, 25, 1, 30, 0)
        self.mon.run_report()
        self.assertEqual(self.client.alerts, [])
        self.write_history(self.entry_text("2026-11-24 22:40:00", ["a"]))
        self.now = epoch_utc(2026, 11, 25, 1, 45, 0)
        self.mon.process_runs()
        self.mon.run_report()
        self.assertEqual(self.client.alerts, [])                           # já decidido hoje: fica para amanhã

    def test_send_empty_option(self):
        self.cfg.report_send_empty = True
        self.now = epoch_utc(2026, 11, 25, 1, 30, 0)
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 1)
        self.assertIn("Nenhuma atualização", self.client.alerts[0].telegram_text())

    def test_failed_channel_is_retried_without_resending_the_others(self):
        other = FakeNotifier(ok=False)
        other.name = "email"
        self.mon.client_notifiers = [self.client, other]
        self.write_history(self.entry_text("2026-11-24 17:00:00", ["a"]))
        self.mon.process_runs()
        self.now = epoch_utc(2026, 11, 25, 1, 30, 0)
        self.assertFalse(self.mon.run_report())
        self.assertEqual((len(self.client.alerts), len(other.alerts)), (1, 1))
        self.assertEqual(len(self.db.unreported_runs()), 1)                # nada marcado como reportado ainda
        other.ok = True
        self.now += am.RETRY_INTERVAL + 1
        self.assertTrue(self.mon.run_report())
        self.assertEqual((len(self.client.alerts), len(other.alerts)), (1, 2))
        self.assertEqual(self.db.unreported_runs(), [])

    def test_force_sends_now_and_blocks_scheduled_duplicate(self):
        self.write_history(self.entry_text("2026-11-24 17:00:00", ["a"]))
        self.mon.process_runs()
        self.assertTrue(self.mon.run_report(force=True))                   # 18:00, antes do horário
        self.assertEqual(len(self.client.alerts), 1)
        self.now = epoch_utc(2026, 11, 25, 1, 30, 0)
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 1)

    def test_no_history_means_no_op(self):
        mon = am.Monitor(self.cfg, [self.admin], am.State(None), clock=lambda: self.now, persist=False)
        self.assertTrue(mon.process_runs())
        self.assertTrue(mon.run_report(force=True))

    def test_seconds_to_report(self):
        self.assertEqual(self.mon.seconds_to_report(), 4 * 3600 + 30 * 60)  # 18:00 -> 22:30


class ReportMessageTests(unittest.TestCase):
    def runs(self):
        return [am.RunRecord(1, epoch_utc(2026, 11, 24, 13, 0, 0), None, 4, 0,
                             [am.PackageResult("libc6:amd64", "1", "2", True)]),
                am.RunRecord(2, epoch_utc(2026, 11, 24, 20, 0, 0), None, 1, 1,
                             [am.PackageResult("<b>x</b>:amd64", "1", "2", False)])]

    def report(self, **kw):
        args = dict(hostname="srv", ips="10.0.0.1", day="2026-11-24", runs=self.runs(),
                    admin_name="Henrique Fagundes", tz="America/Sao_Paulo")
        args.update(kw)
        return am.DailyReport(**args)

    def test_totals_and_headline(self):
        report = self.report()
        self.assertEqual((report.total, report.ok, report.failed), (6, 5, 1))
        text = report.telegram_text()
        self.assertIn("O administrador Henrique Fagundes atualizou o servidor 2 vezes em 24/11/2026.", text)
        self.assertIn("Pacotes atualizados: <b>6</b>", text)
        self.assertIn("Com sucesso: <b>5</b>", text)
        self.assertIn("Com falha: <b>1</b>", text)
        self.assertEqual(report.subject, "[srv] Relatório diário de atualizações - 24/11/2026")

    def test_singular_and_anonymous(self):
        report = self.report(runs=self.runs()[:1], admin_name="")
        self.assertIn("A equipe técnica atualizou o servidor 1 vez em", report.headline())

    def test_email_is_escaped_and_has_local_times(self):
        report = self.report(pending=3, reboot=True)
        page = report.email_html()
        self.assertNotIn("<b>x</b>", page)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)
        self.assertIn("10:00", page)                    # 13:00 UTC em São Paulo
        self.assertIn("17:00", page)
        self.assertIn("Reinicialização pendente", page)
        self.assertIn("Henrique Fagundes", page)
        plain = report.email_text()
        self.assertIn("Com falha: 1", plain)
        self.assertIn("[FALHOU]", plain)

    def test_package_list_can_be_hidden(self):
        report = self.report(package_list=False)
        self.assertNotIn("libc6", report.email_html())
        self.assertNotIn("libc6", report.email_text())


class EmailLayoutTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(am.fmt_duration(42), "42 s")
        self.assertEqual(am.fmt_duration(312), "5 min 12 s")
        self.assertEqual(am.fmt_duration(3900), "1 h 05 min")
        self.assertEqual(am.fmt_duration(-5), "0 s")

    def test_success_bar_never_claims_100_with_failures(self):
        self.assertEqual(am._success_bar(0, 0), "")
        bar = am._success_bar(199, 1)
        self.assertIn("99%", bar.replace("99%\"", "99%"))
        self.assertNotIn(">100%<", bar)
        self.assertIn(">100%<", am._success_bar(5, 0))
        self.assertIn(">0%<", am._success_bar(0, 3))

    def test_cards_and_pills_render_values(self):
        cards = am._stat_cards([(7, "Pacotes", am.BLUE), (0, "Falhas", am.RED)])
        self.assertIn(">7<", cards)
        self.assertIn("Falhas", cards)
        self.assertNotIn("calc(", cards)                       # Outlook não entende

    def test_emails_are_self_contained_and_escaped(self):
        run = am.RunRecord(1, 1000, 1300, 0, 1, [am.PackageResult("<img src=x>:amd64", "1", "2", False)])
        for page in (am.Alert("new", "h<script>", "i", [am.Update("<img src=x>", "1", "2", True)]).email_html(),
                     am.DailyReport("h", "i", "2026-11-24", [run], "<script>").email_html()):
            self.assertNotIn("<script>", page)
            self.assertNotIn("<img", page)                      # nada de imagens externas/remotas
            self.assertIn("&lt;img src=x&gt;", page)
            self.assertIn("lang=\"pt-BR\"", page)

    def test_empty_report_and_test_banner(self):
        page = am.DailyReport("h", "i", "2026-11-24", []).email_html()
        self.assertIn("Nenhuma atualização foi realizada", page)
        self.assertIn("SEM MOVIMENTO", page)
        self.assertIn("Mensagem de teste", am.DailyReport("h", "i", "2026-11-24", [], test=True).email_html())

    def test_preheader_summarizes_report(self):
        run = am.RunRecord(1, 1000, None, 3, 1, [])
        page = am.DailyReport("h", "i", "2026-11-24", [run]).email_html()
        self.assertIn("4 pacotes atualizados, 3 com sucesso e 1 com falha", page)


class AdminAlertEmailTests(unittest.TestCase):
    def alert(self, updates, kind="new", **kw):
        return am.Alert(kind, "srv", "10.0.0.1", updates, detected_at=epoch_utc(2026, 11, 24, 13, 0, 0),
                        tz="America/Sao_Paulo", **kw)

    def test_kernel_alert_is_red_critical_and_points_to_analyst(self):
        page = self.alert([upd("linux-image-amd64"), upd("openssl", sec=True), upd("vim")], reboot=True,
                          reboot_pkgs=["linux-image"]).email_html()
        self.assertIn("CRÍTICO", page)
        self.assertIn("#dc2626", page)
        self.assertIn("Fale com o Analista de Infraestrutura", page)
        self.assertIn("agendar a instalação", page)
        self.assertNotIn("sudo ", page)                           # o e-mail não ensina a atualizar
        self.assertIn("Detectado em", page)
        self.assertIn("24/11/2026 às 10:00", page)              # 13:00 UTC em São Paulo
        self.assertIn("Reinicialização pendente", page)
        self.assertIn("Kernel", page)
        self.assertIn("Segurança", page)

    def test_plain_and_security_variants(self):
        plain = self.alert([upd("vim"), upd("curl")]).email_html()
        self.assertIn("ATUALIZAÇÕES", plain)
        self.assertNotIn("CRÍTICO", plain)
        sec = self.alert([upd("openssl", sec=True)]).email_html()
        self.assertIn("SEGURANÇA", sec)
        self.assertIn("Correções de segurança", sec)

    def test_reminder_cleared_reboot_and_test_render(self):
        self.assertIn("Lembrete", self.alert([upd("vim")], kind="reminder").email_html())
        cleared = self.alert([], kind="cleared").email_html()
        self.assertIn("EM DIA", cleared)
        self.assertNotIn("Analista de Infraestrutura", cleared)
        reboot = self.alert([], kind="reboot", reboot=True, reboot_pkgs=["libc6"]).email_html()
        self.assertIn("agendar a reinicialização", reboot)
        self.assertIn("Não reinicie o servidor", reboot)
        text = self.alert([], kind="reboot", reboot=True, reboot_pkgs=["libc6"]).email_text()
        self.assertIn("Analista de Infraestrutura", text)
        self.assertIn("agendar a instalação", self.alert([upd("vim")]).email_text())
        self.assertNotIn("Analista", self.alert([], kind="cleared").email_text())
        self.assertIn("REINICIAR", reboot)
        self.assertIn("libc6", reboot)
        self.assertIn("TESTE", self.alert([upd("x")], kind="test").email_html())

    def test_works_without_detection_time_and_truncates_long_lists(self):
        page = am.Alert("new", "srv", "ip", [upd("p%d" % i) for i in range(130)]).email_html()
        self.assertNotIn("Detectado em", page)
        self.assertIn("e mais 30 pacote(s)", page)

    def test_monitor_stamps_detection_time(self):
        notifier = FakeNotifier()
        cfg = am.Config()
        cfg.update_cache = False
        mon = am.Monitor(cfg, [notifier], am.State(None), collector=lambda _u: [upd("a")], hostname="srv",
                         ips_func=lambda: "ip", reboot_func=lambda: (False, []), clock=lambda: 5000.0, persist=False)
        mon.run_cycle()
        self.assertEqual(notifier.alerts[0].detected_at, 5000.0)


class ImmediateDetectionTests(unittest.TestCase):
    def test_signature_and_settling(self):
        with tempfile.TemporaryDirectory() as tmp:
            lists = os.path.join(tmp, "lists")
            os.mkdir(lists)
            status = os.path.join(tmp, "status")
            with open(status, "w") as handle:
                handle.write("x")
            before = am.apt_signature((lists, status))
            self.assertEqual(before, am.apt_signature((lists, status)))
            self.assertEqual(am.apt_signature((os.path.join(tmp, "nao-existe"),)), (0.0,))
            os.utime(lists, (1000, 1000))
            after = am.apt_signature((lists, status))
            self.assertNotEqual(before, after)
            self.assertFalse(am.apt_changed(before, after, now=max(after) + 5))        # apt ainda mexendo
            self.assertTrue(am.apt_changed(before, after, now=max(after) + 60))        # assentou: checar
            self.assertFalse(am.apt_changed(after, after, now=max(after) + 60))        # nada novo

    def test_cycle_without_cache_update_uses_override(self):
        seen = []
        cfg = am.Config()
        cfg.update_cache = True
        mon = am.Monitor(cfg, [FakeNotifier()], am.State(None), collector=lambda u: seen.append(u) or [],
                         hostname="srv", ips_func=lambda: "ip", reboot_func=lambda: (False, []), persist=False)
        mon.run_cycle()
        mon.run_cycle(update_cache=False)
        self.assertEqual(seen, [True, False])


DAY = 86400


class PendingTrackingTests(unittest.TestCase):
    def test_first_seen_survives_version_bumps_and_resets_when_installed(self):
        db = am.HistoryDB(":memory:", since_ts=0)
        db.sync_pending([am.Update("openssl", "1", "2", True), am.Update("vim", "1", "2", False)], 1000)
        db.sync_pending([am.Update("openssl", "1", "3", True)], 5000)          # versão nova; vim foi instalado
        pkgs = {p.name: p for p in db.pending_packages()}
        self.assertEqual(list(pkgs), ["openssl"])
        self.assertEqual((pkgs["openssl"].candidate, pkgs["openssl"].first_seen), ("3", 1000))
        db.sync_pending([], 6000)
        self.assertEqual(db.pending_packages(), [])
        db.sync_pending([am.Update("openssl", "3", "4", True)], 9000)           # voltou a ficar pendente: relógio zera
        self.assertEqual(db.pending_packages()[0].first_seen, 9000)

    def test_overdue_is_strictly_more_than_n_days_and_returns_everything(self):
        db = am.HistoryDB(":memory:", since_ts=0)
        db.sync_pending([am.Update("velho", "1", "2", False)], 0)
        db.sync_pending([am.Update("velho", "1", "2", False), am.Update("novo", "1", "2", False)], 2 * DAY)
        self.assertEqual(db.overdue(3 * DAY, 3), [])                           # exatamente 3 dias: ainda não
        overdue = db.overdue(3 * DAY + 1, 3)
        self.assertEqual([p.name for p in overdue], ["velho", "novo"])         # lista TODOS os pendentes
        self.assertEqual(db.overdue(30 * DAY, 0), [])                          # 0 desativa
        self.assertEqual(db.overdue(30 * DAY, -1), [])

    def test_config_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = "[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n" % TOKEN
            self.assertEqual(am.load_config(write_conf(tmp, base)).pending_alert_days, 3.0)
            self.assertEqual(am.load_config(write_conf(tmp, base + "[Report]\nPENDING_ALERT_DAYS=5\n")).pending_alert_days, 5.0)
            self.assertEqual(am.load_config(write_conf(tmp, base + "[Report]\nPENDING_ALERT_DAYS=0\n")).pending_alert_days, 0.0)
            for bad in ("-1", "tres"):
                with self.assertRaises(am.ConfigProblem):
                    am.load_config(write_conf(tmp, base + "[Report]\nPENDING_ALERT_DAYS=%s\n" % bad))


class OverdueReportFlowTests(unittest.TestCase):
    TZ = "America/Sao_Paulo"

    def setUp(self):
        self.client = FakeNotifier()
        self.client.name = "cliente"
        self.now = epoch_utc(2026, 11, 20, 15, 0, 0)               # 12:00 em São Paulo
        self.updates = [am.Update("openssl", "1", "2", True), am.Update("vim", "1", "2", False)]
        cfg = am.Config()
        cfg.update_cache = False
        cfg.report_tz = self.TZ
        cfg.admin_name = "Henrique Fagundes"
        self.cfg = cfg
        self.db = am.HistoryDB(":memory:", since_ts=0)
        self.mon = am.Monitor(cfg, [FakeNotifier()], am.State(None), collector=lambda _u: self.updates, hostname="srv",
                              ips_func=lambda: "10.0.0.1", reboot_func=lambda: (False, []), clock=lambda: self.now,
                              persist=True, client_notifiers=[self.client], history=self.db,
                              history_log=os.path.join(tempfile.gettempdir(), "nao-existe-history.log"))

    def at_report_time(self, days_after_start):
        return epoch_utc(2026, 11, 20 + days_after_start + 1, 1, 30, 0)   # 22:30 em São Paulo do dia (início + n)

    def test_not_reported_before_more_than_three_days(self):
        self.mon.run_cycle()
        self.now = self.at_report_time(2)
        self.mon.run_cycle()
        self.mon.run_report()
        self.assertEqual(self.client.alerts, [])

    def test_overdue_without_any_update_sends_pending_report_with_no_names(self):
        self.mon.run_cycle()
        self.now = self.at_report_time(4)                          # 4 dias e meio depois
        self.mon.run_cycle()
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 1)
        report = self.client.alerts[0]
        self.assertTrue(report.pending_only)
        self.assertEqual([p.name for p in report.overdue], ["openssl", "vim"])     # todos os pendentes
        self.assertEqual(report.oldest_days, 4)
        everything = report.telegram_text() + report.email_text() + report.email_html() + report.subject
        self.assertNotIn("Henrique", everything)                                   # nenhum nome
        self.assertIn("entrar em contato com o administrador do servidor", everything)
        self.assertIn("openssl", everything)
        self.mon.run_report()                                                      # só uma vez no dia
        self.assertEqual(len(self.client.alerts), 1)

    def test_pending_report_repeats_next_day_until_installed(self):
        self.mon.run_cycle()
        self.now = self.at_report_time(4)
        self.mon.run_cycle()
        self.mon.run_report()
        self.now = self.at_report_time(5)
        self.mon.run_cycle()
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 2)
        self.updates = []                                                          # o administrador atualizou tudo
        self.now = self.at_report_time(6)
        self.mon.run_cycle()
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 2)

    def test_runs_and_overdue_go_in_the_same_report(self):
        self.mon.run_cycle()
        self.db.add_run(am.HistoryEntry(self.now + 3 * DAY, None, "apt upgrade", "", False, "", []),
                        [am.PackageResult("a:amd64", "1", "2", True)])
        self.now = self.at_report_time(4)
        self.mon.run_cycle()
        self.mon.run_report()
        self.assertEqual(len(self.client.alerts), 1)
        report = self.client.alerts[0]
        self.assertFalse(report.pending_only)
        self.assertEqual((len(report.runs), len(report.overdue)), (1, 2))
        self.assertIn("(há pendências)", report.subject)
        self.assertIn("Henrique Fagundes", report.telegram_text())                 # o nome só aparece na parte do trabalho feito

    def test_disabled_with_zero_days(self):
        self.cfg.pending_alert_days = 0
        self.mon.run_cycle()
        self.now = self.at_report_time(10)
        self.mon.run_cycle()
        self.mon.run_report()
        self.assertEqual(self.client.alerts, [])

    def test_apt_failure_does_not_wipe_pending_clock(self):
        self.mon.run_cycle()
        self.updates = None
        self.now = self.at_report_time(2)
        self.mon.run_cycle()
        self.updates = [am.Update("openssl", "1", "2", True)]
        self.now = self.at_report_time(4)
        self.mon.run_cycle()
        self.assertEqual(self.db.pending_packages()[0].first_seen, int(epoch_utc(2026, 11, 20, 15, 0, 0)))


class OverdueMessageTests(unittest.TestCase):
    NOW = epoch_utc(2026, 11, 24, 15, 0, 0)

    def pend(self, name, days, sec=False):
        return am.PendingPackage(name, "1", "2", sec, self.NOW - days * DAY - 60)

    def report(self, **kw):
        args = dict(hostname="srv", ips="ip", day="2026-11-24", runs=[], admin_name="Henrique Fagundes",
                    overdue=[self.pend("novo", 1), self.pend("velho", 6, True)], overdue_days=3, now=self.NOW)
        args.update(kw)
        return am.DailyReport(**args)

    def test_sentence_orders_oldest_first_and_counts_security(self):
        report = self.report()
        self.assertEqual([p.name for p in report.overdue], ["velho", "novo"])
        self.assertEqual(report.overdue_sentence(),
                         "Há 2 pacotes aguardando atualização, o mais antigo há 6 dias (1 de segurança).")
        self.assertEqual(report.subject, "[srv] Atenção: atualizações pendentes - 24/11/2026")
        self.assertIn("• velho — 6 dias 🔐", report.telegram_text())
        self.assertIn("• novo — 1 dia", report.telegram_text())

    def test_age_text(self):
        self.assertEqual(am.age_text(self.NOW - 100, self.NOW), "menos de 1 dia")
        self.assertEqual(am.age_text(self.NOW - DAY, self.NOW), "1 dia")
        self.assertEqual(am.age_text(self.NOW - 9 * DAY - 5, self.NOW), "9 dias")
        self.assertEqual(am.age_text(self.NOW + 500, self.NOW), "menos de 1 dia")      # relógio adiantado não quebra

    def test_html_has_table_ages_and_escaping(self):
        page = self.report(overdue=[self.pend("<b>x</b>", 6)]).email_html()
        self.assertIn("Aguardando", page)
        self.assertIn("6 dias", page)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)
        self.assertNotIn("<b>x</b>", page)
        self.assertIn("PENDÊNCIAS", page)
        self.assertIn("Dias de espera", page)

    def test_mixed_report_badge_and_long_list_truncation_in_telegram(self):
        run = am.RunRecord(1, self.NOW, None, 0, 1, [am.PackageResult("a:amd64", "1", "2", False)])
        mixed = self.report(runs=[run], overdue=[self.pend("p%d" % i, 5) for i in range(30)])
        self.assertIn("ATENÇÃO", mixed.email_html())
        text = mixed.telegram_text()
        self.assertIn("… e mais 5.", text)
        self.assertLess(len(text), 4096)                                            # limite do Telegram

    def test_no_overdue_keeps_old_behaviour(self):
        report = am.DailyReport("srv", "ip", "2026-11-24", [am.RunRecord(1, 0, None, 1, 0, [])], "Ana", pending=3)
        self.assertFalse(report.pending_only)
        self.assertIn("Ainda aguardam atualização: <b>3</b>", report.telegram_text())
        self.assertNotIn("Sugerimos", report.telegram_text())


class DocumentationExampleTests(unittest.TestCase):
    """O exemplo de plus/docs/exemplo-configuracao.md precisa continuar válido (e fictício)."""

    DOC = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "exemplo-configuracao.md")

    def example(self):
        with open(self.DOC, encoding="utf-8") as handle:
            text = handle.read()
        start = text.index("```ini\n") + len("```ini\n")
        return text[start:text.index("\n```", start)] + "\n"

    def test_example_loads_with_the_four_channels_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = am.load_config(write_conf(tmp, self.example()))
        self.assertEqual(cfg.channels(), ["telegram", "email"])                 # analista
        self.assertEqual(cfg.client_channels(), ["telegram", "email"])          # cliente
        self.assertEqual(cfg.chat_ids, ["12345678"])
        self.assertEqual(cfg.client_chat_ids, ["-1009876543210"])
        self.assertNotEqual(cfg.bot_token, cfg.client_bot_token)                 # bots diferentes
        self.assertEqual(cfg.email["recipients"], ["analista@exemplo.com"])
        self.assertEqual(cfg.client_email["recipients"], ["cliente@empresa.exemplo.com"])
        self.assertEqual((cfg.admin_name, cfg.report_time, cfg.report_tz, cfg.pending_alert_days),
                         ("Maria Souza", (22, 30), "America/Sao_Paulo", 3.0))
        self.assertEqual((cfg.interval_hours, cfg.report_send_empty, cfg.report_package_list), (1.0, False, True))

    def test_example_has_only_fictitious_data(self):
        text = self.example()
        self.assertIsNone(re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text), "IP real no exemplo")
        self.assertNotRegex(text, r"[A-Za-z0-9._-]+@(?!exemplo\.com|empresa\.exemplo\.com)[A-Za-z0-9.-]+")   # só domínios fictícios
        for token in re.findall(r"BOT_TOKEN=(\S+)", text):
            self.assertIn("Exemplo", token)                                      # nunca um token de verdade

    def test_documented_example_is_linked_from_the_docs(self):
        base = os.path.join(os.path.dirname(__file__), "..", "..")
        for rel in ("README.md", os.path.join("docs", "configuracao.md")):
            with open(os.path.join(base, rel), encoding="utf-8") as handle:
                self.assertTrue("exemplo-configuracao.md" in handle.read(), "falta o link para o exemplo em " + rel)


class ReportCLITests(unittest.TestCase):
    def test_report_requires_client_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = write_conf(tmp, "[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n[Monitor]\nLOG_FILE=\n"
                                   "[Report]\nDB_FILE=%s\n" % (TOKEN, os.path.join(tmp, "h.db")))
            self.assertEqual(am.main(["-c", conf, "--report"]), am.EX_CONFIG)
            self.assertEqual(am.main(["-c", conf, "--report", "--dry-run"]), 0)


class RebootReminderTests(unittest.TestCase):
    """Lembrete de reinicialização pendente (REBOOT_REMINDER_DAYS)."""

    def make(self, updates=(), reboot=(True, ["libc6"]), notifier=None, **cfg_over):
        cfg = am.Config()
        cfg.update_cache = False
        for key, value in cfg_over.items():
            setattr(cfg, key, value)
        self.notifier = notifier or FakeNotifier()
        self.updates = list(updates)
        self.reboot = reboot
        self.now = 1000000.0
        self.state = am.State(None)
        return am.Monitor(cfg, [self.notifier], self.state, collector=lambda _u: self.updates, hostname="srv",
                          ips_func=lambda: "10.0.0.1", reboot_func=lambda: self.reboot,
                          clock=lambda: self.now, persist=False)

    def test_default_is_daily(self):
        self.assertEqual(am.Config().reboot_reminder_days, 1)

    def test_reminder_every_day_until_reboot(self):
        mon = self.make()
        mon.run_cycle()
        self.now += 86399
        mon.run_cycle()
        self.assertEqual(len(self.notifier.alerts), 1)
        self.now += 1
        mon.run_cycle()
        first, second = self.notifier.alerts
        self.assertEqual((first.kind, first.reminder), ("reboot", False))
        self.assertEqual((second.kind, second.reminder), ("reboot", True))
        self.assertIn("Lembrete", second.subject)
        self.assertIn("Lembrete", second.title)
        self.assertIn("Pendente há 1 dia", second.summary_line())
        self.assertIn("Pendente desde", second.email_html())
        self.assertNotIn("Lembrete", first.subject)
        self.reboot = (False, [])               # reiniciou
        self.now += 86400 * 3
        mon.run_cycle()
        self.assertEqual(len(self.notifier.alerts), 2)
        self.assertEqual((self.state.reboot_notified, self.state.reboot_since), (False, 0))
        self.reboot = (True, ["kernel"])        # outra atualização pede reinício: aviso novo, não lembrete
        mon.run_cycle()
        self.assertEqual((self.notifier.alerts[-1].kind, self.notifier.alerts[-1].reminder), ("reboot", False))

    def test_zero_keeps_single_alert(self):
        mon = self.make(reboot_reminder_days=0)
        for _ in range(10):
            mon.run_cycle()
            self.now += 86400
        self.assertEqual(len(self.notifier.alerts), 1)

    def test_reminder_does_not_drift(self):
        """Checagem a cada 7 h e lembrete diário: o lembrete sai na primeira checagem depois de cada 24 h."""
        mon = self.make()
        start = self.now
        sent = []
        for hours in range(0, 85, 7):
            self.now = start + hours * 3600
            before = len(self.notifier.alerts)
            mon.run_cycle()
            if len(self.notifier.alerts) > before:
                sent.append(hours)
        self.assertEqual(sent, [0, 28, 49, 77])     # sem a correção: 0, 28, 56, 84

    def test_update_alert_counts_as_reboot_notice(self):
        mon = self.make(updates=[upd("a")])
        mon.run_cycle()
        self.assertEqual([a.kind for a in self.notifier.alerts], ["new"])
        self.assertTrue(self.notifier.alerts[0].reboot)
        self.now += 3600
        mon.run_cycle()
        self.assertEqual(len(self.notifier.alerts), 1)
        self.now += 86400
        mon.run_cycle()
        self.assertEqual([(a.kind, a.reminder) for a in self.notifier.alerts], [("new", False), ("reboot", True)])

    def test_failed_reminder_is_retried(self):
        mon = self.make()
        mon.run_cycle()
        self.notifier.ok = False
        self.now += 86400
        self.assertFalse(mon.run_cycle())
        self.notifier.ok = True
        self.now += 900
        self.assertTrue(mon.run_cycle())
        self.assertEqual([a.reminder for a in self.notifier.alerts], [False, True, True])
        self.now += 3600
        mon.run_cycle()
        self.assertEqual(len(self.notifier.alerts), 3)

    def test_state_roundtrip_and_upgrade_from_1_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            with open(path, "w") as handle:
                json.dump({"packages": [], "last_notified": 500.0, "reboot_notified": True}, handle)
            old = am.State(path).load()
            self.assertEqual((old.reboot_notified, old.reboot_notified_at, old.reboot_since), (True, 500.0, 500.0))
            old.reboot_notified_at, old.reboot_since = 900.0, 800.0
            old.save()
            new = am.State(path).load()
            self.assertEqual((new.reboot_notified_at, new.reboot_since), (900.0, 800.0))

    def test_restart_keeps_reminder_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            first = self.make()
            first.state = am.State(path)
            first.persist = True
            first.run_cycle()
            alerts = self.notifier.alerts
            second = self.make()
            self.notifier.alerts = alerts
            self.now += 3600
            second.state = am.State(path).load()
            second.persist = True
            second.run_cycle()                  # reiniciou o serviço: não repete o aviso
            self.assertEqual(len(alerts), 1)
            self.now += 86400
            second.run_cycle()
            self.assertEqual([a.reminder for a in alerts], [False, True])

    def test_config_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = "[Telegram]\nBOT_TOKEN=%s\nCHAT_IDS=1\n" % TOKEN
            self.assertEqual(am.load_config(write_conf(tmp, base)).reboot_reminder_days, 1)
            cfg = am.load_config(write_conf(tmp, base + "[Monitor]\nREBOOT_REMINDER_DAYS=0.5\n"))
            self.assertEqual(cfg.reboot_reminder_days, 0.5)
            for bad in ("-1", "abc"):
                with self.assertRaises(am.ConfigProblem, msg=bad):
                    am.load_config(write_conf(tmp, base + "[Monitor]\nREBOOT_REMINDER_DAYS=%s\n" % bad))


class AptBootTimeTests(unittest.TestCase):
    def test_real_proc(self):
        """No sistema de verdade: o PID 1 subiu antes deste teste e depois do boot do kernel."""
        now = am.time.time()
        boot = am.boot_time()
        self.assertLess(boot, now)
        self.assertGreater(boot, now - am.time.clock_gettime(am.CLOCK_BOOTTIME) - 5)


class AptRebootDetectionTests(unittest.TestCase):
    """Reinício pendente no Debian/Ubuntu: reboot-required ou pacote crítico atualizado depois do boot."""

    BOOT = 1700000000

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.info = os.path.join(self.root, "info")
        self.proc = os.path.join(self.root, "proc")
        self.flag = os.path.join(self.root, "reboot-required")
        os.makedirs(self.info)
        os.makedirs(os.path.join(self.proc, "1"))
        self.status = os.path.join(self.root, "status")
        self.set_status()
        self.set_boot(self.BOOT, self.BOOT)
        # O relógio do teste: 5 dias depois do boot do kernel.
        for name, value in (("time", lambda: self.now), ("clock_gettime", lambda _clock: self.now - self.BOOT)):
            patcher = unittest.mock.patch.object(am.time, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def set_boot(self, btime, pid1):
        with open(os.path.join(self.proc, "stat"), "w") as handle:
            handle.write("cpu  1 2 3 4\nintr 5\nctxt 6\nbtime %d\nprocesses 7\n" % btime)
        self.now = btime + 86400 * 5
        ticks = int((pid1 - btime) * os.sysconf("SC_CLK_TCK"))
        with open(os.path.join(self.proc, "1", "stat"), "w") as handle:
            handle.write("1 (meu (init) x) S 0 1 1 0 -1 4194560 1 2 3 4 5 6 7 8 20 0 1 0 %d 170000 900\n" % ticks)

    def set_status(self, *states):
        with open(self.status, "w") as handle:
            for name, state in states:
                handle.write("Package: %s\nStatus: %s\nVersion: 1\n\n" % (name, state))

    def pkg(self, name, when):
        path = os.path.join(self.info, name + ".list")
        with open(path, "w") as handle:
            handle.write("/.\n")
        os.utime(path, (when, when))

    def check(self):
        return am.reboot_required(self.flag, self.info, self.proc, self.status)

    def test_nothing_updated_since_boot(self):
        self.pkg("libc6:amd64", self.BOOT - 3600)
        self.pkg("linux-image-6.1.0-59-amd64", self.BOOT - 3600)
        self.pkg("vim", self.BOOT + 3600)          # não é crítico
        self.assertEqual(self.check(), (False, []))

    def test_core_packages_updated_after_boot(self):
        self.pkg("libc6:amd64", self.BOOT + 60)
        self.pkg("systemd", self.BOOT + 60)
        self.pkg("dbus", self.BOOT - 60)
        self.pkg("intel-microcode", self.BOOT + 60)
        self.pkg("linux-image-6.1.0-60-amd64", self.BOOT + 60)
        self.pkg("linux-headers-6.1.0-60-amd64", self.BOOT + 60)
        self.pkg("libc6-dev:amd64", self.BOOT + 60)
        self.assertEqual(self.check(), (True, ["intel-microcode", "libc6", "linux-image-6.1.0-60-amd64", "systemd"]))

    def test_reboot_required_file_is_merged(self):
        with open(self.flag, "w") as handle:
            handle.write("*** System restart required ***\n")
        with open(self.flag + ".pkgs", "w") as handle:
            handle.write("dbus\nlibc6\n")
        self.pkg("libc6:amd64", self.BOOT + 60)
        self.assertEqual(self.check(), (True, ["dbus", "libc6"]))
        os.remove(self.flag + ".pkgs")
        self.pkg("libc6:amd64", self.BOOT - 60)
        self.assertEqual(self.check(), (True, []))

    def test_container_uses_pid1_start(self):
        """Num contêiner o btime é o do hospedeiro: vale o início do PID 1 (o mais recente)."""
        self.pkg("libc6:amd64", self.BOOT + 600)
        self.set_boot(self.BOOT, self.BOOT + 3600)
        self.assertEqual(self.check(), (False, []))
        self.assertEqual(am.boot_time(self.proc), self.BOOT + 3600)

    def test_proc1_date_is_ignored(self):
        """No /proc próprio do serviço, a data de /proc/1 é a do início do serviço (falha da 1.2.0)."""
        self.pkg("linux-image-6.1.0-60-amd64", self.BOOT + 600)
        late = self.BOOT + 86400
        os.utime(os.path.join(self.proc, "1"), (late, late))
        self.assertEqual(self.check(), (True, ["linux-image-6.1.0-60-amd64"]))

    def test_falls_back_to_btime(self):
        os.remove(os.path.join(self.proc, "1", "stat"))
        self.assertEqual(am.boot_time(self.proc), self.BOOT)

    def test_removed_old_kernel_does_not_count(self):
        """O autoremove de um kernel antigo regrava o .list dele, mas não pede reinício."""
        self.pkg("linux-image-6.1.0-58-amd64", self.BOOT + 60)
        self.set_status(("linux-image-6.1.0-58-amd64", "deinstall ok config-files"))
        self.assertEqual(self.check(), (False, []))
        self.pkg("linux-image-6.1.0-60-amd64", self.BOOT + 60)
        self.pkg("libc6:amd64", self.BOOT + 60)
        self.set_status(("linux-image-6.1.0-58-amd64", "deinstall ok config-files"),
                        ("linux-image-6.1.0-60-amd64", "install ok installed"),
                        ("libc6", "deinstall ok config-files"), ("libc6", "install ok installed"))
        self.assertEqual(self.check(), (True, ["libc6", "linux-image-6.1.0-60-amd64"]))

    def test_without_proc_only_the_file_counts(self):
        self.pkg("libc6:amd64", self.BOOT + 60)
        self.assertEqual(am.reboot_required(self.flag, self.info, os.path.join(self.root, "nada")), (False, []))
        self.assertIsNone(am.boot_time(os.path.join(self.root, "nada")))

    def test_missing_dpkg_dir(self):
        self.assertEqual(am.updated_since(0, os.path.join(self.root, "nada")), [])

    def test_backend_uses_real_paths(self):
        needed, pkgs = am.Backend().reboot_required()
        self.assertIsInstance(needed, bool)
        self.assertIsInstance(pkgs, list)


if __name__ == "__main__":
    unittest.main()
