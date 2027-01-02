import json
import os
import selectors
import subprocess
import sys
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTBOT_CONFIG = REPO_ROOT / 'local-testbot.json'
TESTBOT_RUNNER = REPO_ROOT / 'tests' / 'run_testbot.py'


class TestIrcE2E(unittest.TestCase):
    def test_irc_private_message_passcode_reply(self):
        self.assertTrue(
            TESTBOT_CONFIG.exists(),
            f'Missing {TESTBOT_CONFIG}. Copy local-testbot.json.template to local-testbot.json first.',
        )
        with TESTBOT_CONFIG.open('r', encoding='utf-8') as f:
            config = json.load(f)

        e2e_cfg = config.get('e2e_testbot') or {}
        timeout = float(e2e_cfg.get('reply_timeout_seconds', 300))
        target_prefix = e2e_cfg.get('target_nick_prefix', 'KDZBot')

        irc_connections = config.get('connections', {}).get('irc', {})
        testbot_connection = None
        for name, connection in irc_connections.items():
            if connection.get('InitialBotNick') == 'testkdz':
                testbot_connection = (name, connection)
                break
        self.assertIsNotNone(
            testbot_connection,
            "local-testbot.json must contain an IRC connection with InitialBotNick 'testkdz'",
        )

        env = os.environ.copy()
        env['KDZMEDIABOT_CONFIG'] = str(TESTBOT_CONFIG)
        env['PYTHONUNBUFFERED'] = '1'

        proc = subprocess.Popen(
            [sys.executable, '-u', str(TESTBOT_RUNNER)],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1,
        )

        sel = selectors.DefaultSelector()
        sel.register(proc.stdout, selectors.EVENT_READ)
        output = []
        reply_line = None
        error_line = None
        deadline = time.time() + timeout

        try:
            while time.time() < deadline:
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                events = sel.select(timeout=min(0.5, remaining))
                if not events:
                    if proc.poll() is not None:
                        break
                    continue

                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    continue

                line = line.rstrip('\n')
                output.append(line)

                if 'cannot connect to Java backend' in line:
                    error_line = line
                    break
                if 'Connection refused' in line or 'Errno 111' in line:
                    error_line = line
                    break
                if line.startswith('E2E_PRIVMSG_FROM '):
                    reply_line = line
                    break
        finally:
            sel.close()
            try:
                proc.stdout.close()
            except Exception:
                pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

        if error_line is not None:
            tail = '\n'.join(output[-60:])
            if 'cannot connect to Java backend' in error_line:
                self.fail(
                    'Received AI error message from kdzbot IRC bot, which should not happen:\n'
                    + error_line
                )
            self.fail(
                'IRCTestBot could not complete the test (connection/server error):\n'
                + error_line
                + '\n--- testbot output tail ---\n'
                + tail
            )

        if reply_line is None:
            tail = '\n'.join(output[-60:])
            self.fail(
                f'Did not receive any private message from a {target_prefix}* IRC user '
                f'within {timeout:g} seconds.\n--- testbot output tail ---\n' + tail
            )


if __name__ == '__main__':
    unittest.main()
