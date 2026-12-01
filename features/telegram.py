"""Trimitere de notificari pe Telegram (bot propriu). Tokenul si chat-ul se seteaza din Setari (secret in config.json). Alegi ce tipuri de mesaje merg pe Telegram."""
import json

DEFAULT_KINDS = dict(alert=True, maint=True, report=True, app_update=True, low_batt=False, update=False, charge_done=False, charge_cost=False, plugged=False, door=False, rule=False, handoff=True, test=True)


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('NOTIFY_SINKS', 'OWN', 'cget', 'http', 'log', 'route',)
PROVIDES = ('TELEGRAM_SEND',)
# --- /dependente ---


def init(ctx):
    def creds():
        return str(ctx.cget('telegram_token', 'TELEGRAM_TOKEN', '')), str(ctx.cget('telegram_chat', 'TELEGRAM_CHAT', ''))

    def kinds():
        k = dict(DEFAULT_KINDS)
        k.update({a: bool(b) for a, b in (ctx.OWN.kv_get('telegram_kinds', {}) or {}).items() if a in k})
        return k

    def send(text, force=False):
        tok, chat = creds()
        if not (tok and chat):
            return dict(ok=False, reason='Telegram nu e configurat (token + chat în Setări).')
        try:
            c, r = ctx.http('https://api.telegram.org/bot%s/sendMessage' % tok, dict(chat_id=chat, text=text[:4000], disable_web_page_preview=True), timeout=15)
        except Exception as e:  # noqa
            ctx.log('telegram: %s' % str(e).replace(tok, '***'))
            return dict(ok=False, reason='Nu pot ajunge la Telegram.')
        if c != 200:
            return dict(ok=False, reason='Telegram a răspuns %s: %s' % (c, str((r or {}).get('description', ''))[:120]))
        return dict(ok=True)

    def sink(kind, title, msg, data):
        if kinds().get(kind) and all(creds()):
            r = send('%s\n%s' % (title, msg))
            if not r['ok']:
                ctx.log('telegram (%s): %s' % (kind, r['reason']))

    ctx.NOTIFY_SINKS.append(sink)
    ctx.TELEGRAM_SEND = send

    @ctx.route('GET', '/api/telegram/status', role='admin')
    def status(h, a):
        tok, chat = creds()
        return dict(configured=bool(tok and chat), kinds=kinds())

    @ctx.route('POST', '/api/telegram/kinds', pin=True, role='admin')
    def set_kinds(h, b):
        ctx.OWN.kv_set('telegram_kinds', {k: bool(b.get(k)) for k in DEFAULT_KINDS})
        return dict(ok=True, kinds=kinds())

    @ctx.route('POST', '/api/telegram/test', pin=True, role='admin')
    def test(h, b):
        return send('🔔 Test Telegram\nNotificările din aplicația Tesla ajung aici.')
