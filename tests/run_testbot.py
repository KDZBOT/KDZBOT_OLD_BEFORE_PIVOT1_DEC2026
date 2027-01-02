#!/usr/bin/env python3
"""Standalone IRC bot runner used by the e2e test.

The bot loads its configuration from the file pointed to by the
KDZMEDIABOT_CONFIG environment variable (normally local-testbot.json).
It joins the configured e2e channel, looks for an IRC user whose nick
matches the configured prefix (KDZBot*) and sends that user a private
message.
"""

import asyncio
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import settings  # noqa: E402
from ircbich import IrcBich  # noqa: E402


class E2ETestBot(IrcBich):
    """IrcBich variant with e2e test hooks for joining/sending/reporting."""

    def __init__(self, settings_key, connection_settings, config, section_key):
        super().__init__(settings_key, connection_settings, config, section_key)
        e2e = config.get('e2e_testbot') or {}
        self.e2e_channel = e2e.get('channel', '#kdzbot')
        self.e2e_nick_prefix = e2e.get('target_nick_prefix', 'KDZBot')
        self.e2e_message = e2e.get('message', '!ai please reply with passcode123')
        self._e2e_join_requested = False
        self._e2e_joined = False
        self._e2e_join_timer = None
        self._e2e_sent_to = set()

    async def get_line_async(self, client_socket):
        line = await super().get_line_async(client_socket)
        if line:
            try:
                text = line.decode('utf-8', errors='ignore')
            except Exception:
                text = ''
            if text:
                self._handle_e2e_line(text)
        return line

    def _handle_e2e_line(self, text):
        text = text.rstrip('\r\n')
        if not text:
            return
        parts = text.split()

        # Join the test channel as soon as registration completes.
        if len(parts) >= 2 and parts[1] == '001' and not self._e2e_join_requested:
            self._e2e_join_requested = True
            self._request_e2e_join()
            return

        # Some IRC servers reject JOIN until the client has been connected
        # for a while (Err_TooFast / 421 "You must be connected for at least
        # N seconds before you can use this command"). Retry later.
        if len(parts) >= 4 and parts[1] == '421' and parts[3] == 'JOIN':
            print(
                f"E2E_JOIN_DEFERRED channel={self.e2e_channel}",
                flush=True,
            )
            self._schedule_e2e_join_retry()
            return

        # NAMES reply: :server 353 nick = #channel :nick1 @nick2 ...
        if len(parts) >= 2 and parts[1] == '353':
            try:
                idx = parts.index(self.e2e_channel)
            except ValueError:
                return
            names = parts[idx + 1:]
            if names:
                names[0] = names[0].lstrip(':')
                for raw in names:
                    self._maybe_send_to_nick(raw.lstrip('@+%&~'))
            return

        # A user joined (in case the target bot joins after the testbot).
        if len(parts) >= 3 and parts[1] == 'JOIN':
            join_channel = parts[2].lstrip(':')
            if join_channel.casefold() == self.e2e_channel.casefold():
                nick = parts[0][1:].split('!', 1)[0]
                if nick.casefold() == (self.botName or '').casefold():
                    self._e2e_joined = True
                    if self._e2e_join_timer is not None:
                        self._e2e_join_timer.cancel()
                        self._e2e_join_timer = None
                    print(
                        f"E2E_JOINED channel={self.e2e_channel}",
                        flush=True,
                    )
                else:
                    self._maybe_send_to_nick(nick)
            return

        # Incoming PRIVMSG lines.
        if len(parts) >= 4 and parts[1] == 'PRIVMSG':
            source_nick = parts[0][1:].split('!', 1)[0]
            target = parts[2]
            message = ' '.join(parts[3:])
            if message.startswith(':'):
                message = message[1:]
            if source_nick.casefold().startswith(self.e2e_nick_prefix.casefold()):
                own_nick = (self.botName or '').casefold()
                if target.casefold() == own_nick:
                    print(f"E2E_PRIVMSG_FROM {source_nick}: {message}", flush=True)

    def _request_e2e_join(self):
        if self._e2e_joined:
            return
        print(f"E2E_JOIN_REQUEST channel={self.e2e_channel}", flush=True)
        self.send(f'JOIN {self.e2e_channel}\r\n')

    def _schedule_e2e_join_retry(self):
        if self._e2e_joined or self._e2e_join_timer is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        def _retry():
            self._e2e_join_timer = None
            self._request_e2e_join()

        self._e2e_join_timer = loop.call_later(10, _retry)

    def _maybe_send_to_nick(self, nick):
        if not nick:
            return
        if not nick.casefold().startswith(self.e2e_nick_prefix.casefold()):
            return
        if nick.casefold() == (self.botName or '').casefold():
            return
        if nick in self._e2e_sent_to:
            return
        self._e2e_sent_to.add(nick)
        print(
            f"E2E_SENDING_PRIVMSG target={nick} message={self.e2e_message}",
            flush=True,
        )
        self.send(f'PRIVMSG {nick} :{self.e2e_message}\r\n')


def _select_connection(config):
    irc_section = config.get('connections', {}).get('irc', {})
    for name, connection in irc_section.items():
        if connection.get('InitialBotNick') == 'testkdz':
            return name, connection

    # Fallback: use the first IRC connection if only one exists.
    if irc_section:
        name = next(iter(irc_section))
        return name, irc_section[name]
    return None, None


def main():
    config = settings.getconfig()
    connection_name, connection = _select_connection(config)
    if connection is None:
        raise SystemExit('No IRC connection found in local-testbot.json')

    print(
        f"E2E_TESTBOT_START connection={connection_name} "
        f"nick={connection.get('InitialBotNick')}",
        flush=True,
    )
    bot = E2ETestBot('irc', connection, config, connection_name)
    asyncio.run(bot.login_and_loop_async())


if __name__ == '__main__':
    main()
