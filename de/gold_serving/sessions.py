"""Authenticated ephemeral handles; the caller must revalidate authority on use."""
import base64
from collections import OrderedDict
import hashlib
import hmac
import json
import secrets
import threading
import time

from de.gold_runtime.business_selection import QueryBudgetExceeded
from de.silver.incremental_contract import canonical_bytes


class InvalidCursor(ValueError):
    pass


class SelectionExpired(LookupError):
    pass


class Tokens:
    def __init__(self, key):
        if not isinstance(key, str) or not key.strip() or len(key.encode()) < 32:
            raise ValueError('A separate cursor key of at least 32 bytes is required')
        self.key = key.encode()

    def fingerprint_token(self, scope, fingerprint):
        return hmac.new(self.key, canonical_bytes([scope, fingerprint]), hashlib.sha256).hexdigest()

    def sign(self, fields):
        raw = canonical_bytes(fields)
        body = base64.urlsafe_b64encode(raw).rstrip(b'=')
        signature = hmac.new(self.key, body, hashlib.sha256).digest()
        token = (body + b'.' + base64.urlsafe_b64encode(signature).rstrip(b'=')).decode()
        if len(token) > 2048:
            raise InvalidCursor('Cursor is too large')
        return token

    def verify(self, token):
        if not isinstance(token, str) or len(token) > 2048:
            raise InvalidCursor('Invalid cursor')
        try:
            body, signature = token.encode('ascii').split(b'.')
            decoded = base64.b64decode(signature + b'=' * (-len(signature) % 4), altchars=b'-_', validate=True)
            if not hmac.compare_digest(decoded, hmac.new(self.key, body, hashlib.sha256).digest()):
                raise InvalidCursor('Invalid cursor signature')
            value = json.loads(base64.b64decode(body + b'=' * (-len(body) % 4), altchars=b'-_', validate=True))
            if not isinstance(value, dict):
                raise InvalidCursor('Invalid cursor fields')
            return value
        except (ValueError, UnicodeError, TypeError) as exc:
            raise InvalidCursor('Invalid cursor') from exc


class Sessions:
    """At most two encoded sessions, 8 MiB each, 60 seconds, no durable state."""
    def __init__(self, tokens, *, clock=time.monotonic):
        self.tokens = tokens
        self.clock = clock
        self.instance = secrets.token_hex(16)
        self.items = OrderedDict()
        self.lock = threading.Lock()

    def put(self, value, *, scope, fingerprint, page_size=12):
        if type(page_size) is not int or not 1 <= page_size <= 12:
            raise ValueError('Invalid page size')
        encoded = canonical_bytes(value)
        if len(encoded) > 8 * 1024 * 1024:
            raise QueryBudgetExceeded('Encoded session exceeds 8 MiB')
        sid = secrets.token_hex(16)
        with self.lock:
            self.items[sid] = (self.clock() + 60, encoded, scope, fingerprint, page_size)
            while len(self.items) > 2:
                self.items.popitem(last=False)
        return self.tokens.sign(dict(session=sid, instance=self.instance, scope=scope,
                                     fingerprint=fingerprint, pageSize=page_size, kind='selection', expires=int(time.time())+60))

    def get(self, token, *, scope=None, kind='selection'):
        fields = self.tokens.verify(token)
        required = {'session', 'instance', 'scope', 'fingerprint', 'pageSize', 'kind', 'expires'}
        if kind in ('page','detail'):
            required.add('offset')
        if kind == 'detail':
            required.add('intersection')
        if set(fields) != required or fields.get('kind') != kind:
            raise InvalidCursor('Invalid cursor scope')
        if scope is not None and fields['scope'] != scope:
            raise InvalidCursor('Cursor belongs to another scope')
        with self.lock:
            item = self.items.get(fields['session'])
            if fields['instance'] != self.instance or item is None or self.clock() >= item[0]:
                self.items.pop(fields['session'], None)
                raise SelectionExpired('Selection expired; reopen the intended selector')
            if (fields['scope'], fields['fingerprint'], fields['pageSize']) != item[2:]:
                raise InvalidCursor('Session fields differ')
            if kind in ('page','detail') and (type(fields['offset']) is not int or fields['offset'] < 0
                                   or fields['offset'] % fields['pageSize']):
                raise InvalidCursor('Invalid page offset')
            self.items.move_to_end(fields['session'])
            raw = item[1]
        # This returns stored bytes only. No caller may call these current until
        # the whole selector is revalidated and bounded CH health access passes.
        return fields, json.loads(raw)

    def page_token(self, selection_token, offset, *, intersection=None):
        fields, _ = self.get(selection_token)
        if intersection is not None:
            return self.tokens.sign(dict(fields, kind='detail', offset=offset,intersection=intersection))
        return self.tokens.sign(dict(fields, kind='page', offset=offset))

    def clear(self):
        with self.lock:
            self.items.clear()
