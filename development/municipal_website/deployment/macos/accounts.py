"""Website accounts. Local research tools are an explicit, loopback-only capability."""
from base64 import urlsafe_b64encode
from contextlib import closing
from hashlib import scrypt, sha256
import membership
import site_activity
from membership import digest
from hmac import compare_digest
from http.client import HTTPSConnection, HTTPException
from http.cookies import CookieError, SimpleCookie
import json
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import BoundedSemaphore
from time import time
from urllib.parse import parse_qs, urlencode, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = '/_account/'
CALLBACK = ROOT + 'google/callback'
# Both Reader previews share the local account store and host cookies. Google
# has a registered callback on the admin Reader port, not the regular port.
LOCAL_READER = 'http://127.0.0.1:31982'
LOCAL_GOOGLE = 'http://127.0.0.1:31986'
LIFETIME = 8 * 3600
POLICY = ("default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
          "form-action 'self'; connect-src 'self'")
TYPES = {'.js':'text/javascript', '.css':'text/css', '.html':'text/html', '.svg':'image/svg+xml'}
LINKS = [
    ('Decision Desk', 'http://127.0.0.1:8786/'),
    ('Enrichment', ROOT + 'desk/'),
    ('Collection Desk', 'http://127.0.0.1:8817'),
    ('Evidence graph', 'http://127.0.0.1:8785/?entity=plan%3A304-0540534&candidates=0'),
    ('Analytics', ROOT + 'analytics/'),
    ('Logs', ROOT + 'logs/'),
]


class Rejected(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def email_address(value):
    if not isinstance(value, str) or len(value) > 254 or not re.fullmatch(
        r"[a-zA-Z0-9.!#$%&'*+/=?^_\x60{|}~-]{1,64}@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", value.strip()):
        raise Rejected('invalid_email')
    return value.strip().lower()


def password_hash(password, salt):
    return scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64*1024*1024)


def read_cookie(headers, name):
    try:
        jar = SimpleCookie()
        jar.load(headers.get('Cookie', ''))
        return jar[name].value if name in jar else ''
    except CookieError:
        return ''


def cookie(name, value, life, secure, path=ROOT):
    return ('Set-Cookie', f'{name}={value}; Path={path}; HttpOnly; SameSite=Lax; Max-Age={life}'
            + ('; Secure' if secure else ''))


def google_request(host, path, *, fields=None, access=None):
    """Use fixed TLS endpoints. Never accept an identity or token from browser JavaScript."""
    with closing(HTTPSConnection(host, timeout=10)) as remote:
        if fields:
            remote.request('POST', path, urlencode(fields),
                           {'Content-Type':'application/x-www-form-urlencoded'})
        else:
            remote.request('GET', path, headers={'Authorization':'Bearer ' + access})
        response = remote.getresponse()
        if response.status != 200:
            raise Rejected('google_failed')
        return json.loads(response.read(65536))


class Accounts:
    def __init__(self, directory, desk=None, *, email_only=False):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / 'accounts.sqlite3'
        self.desk = desk
        self.agent_root = None
        self._inspection_key = secrets.token_bytes(32)
        self.google_origins = None
        self.slots = BoundedSemaphore(2)
        self.client = os.getenv('MUNICIPAL_GOOGLE_CLIENT_ID')
        self.secret = os.getenv('MUNICIPAL_GOOGLE_CLIENT_SECRET')
        credentials = directory / 'google.json'
        if email_only:
            self.client = self.secret = None
        elif credentials.is_file():
            config = json.loads(credentials.read_bytes())['web']
            self.client, self.secret = config['client_id'], config['client_secret']
        with closing(self.db()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users(
                    id INTEGER PRIMARY KEY, identity TEXT UNIQUE, email TEXT, salt BLOB,
                    password BLOB, admin INTEGER NOT NULL DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS first_admin ON users(admin) WHERE admin=1;
                CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user INTEGER, expires INT);
                CREATE TABLE IF NOT EXISTS invitations(token TEXT PRIMARY KEY, expires INT);
                CREATE TABLE IF NOT EXISTS oauth(
                    state TEXT PRIMARY KEY, browser TEXT, origin TEXT, verifier TEXT, invite TEXT, expires INT);
                CREATE TABLE IF NOT EXISTS attempts(identity TEXT, expires INT);
            """ + membership.SCHEMA)
        self.path.chmod(0o600)
        # The public service has a different store and no local admin workspace.
        self.activity = None
        if self.desk is not None:
            try:
                self.activity = site_activity.Activity(directory)
            except (OSError, sqlite3.Error):
                pass  # Analytics can be unavailable without preventing sign-in.

    def configure_public_google(self, path, origins):
        # Production keys live outside both the release and writable account state.
        if self.desk is not None or len(origins) != 2 or not all(o.startswith('https://') for o in origins):
            raise ValueError('Google sign-in requires both public HTTPS hosts')
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o027:
            raise ValueError('Google credentials must be private and read-only for the service group')
        web = json.loads(path.read_bytes())['web']
        client, secret = web.get('client_id'), web.get('client_secret')
        if (not isinstance(client, str) or not client.endswith('.apps.googleusercontent.com')
                or not isinstance(secret, str) or not secret.strip()
                or sorted(web.get('redirect_uris', [])) != sorted(o + CALLBACK for o in origins)):
            raise ValueError('Invalid Google client or public callbacks')
        self.client, self.secret = client, secret
        self.google_origins = frozenset(origins)

    def google_enabled(self, origin):
        return bool(self.client and self.secret and
                    (self.google_origins is None or origin in self.google_origins))

    def db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def setup_link(self, origin):
        """Only the local launcher can create this single-use, 15-minute invitation."""
        if not self.desk or not origin.startswith('http://127.0.0.1:'):
            raise ValueError('Local administration only')
        with closing(self.db()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM users WHERE admin=1').fetchone():
                return origin + '/progress-timeline/'
            secret = secrets.token_urlsafe(32)
            db.execute('DELETE FROM invitations')
            db.execute('INSERT INTO invitations VALUES (?,?)', (digest(secret), time()+900))
            return origin + ROOT + '#setup=' + secret

    def launcher_id(self):
        # A second click in Finder may target an already running preview. Confirm that
        # both processes use the same private store before opening any setup URL.
        with closing(self.db()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS desktop(id INTEGER PRIMARY KEY, marker TEXT)')
            db.execute('INSERT OR IGNORE INTO desktop VALUES(1,?)', (secrets.token_hex(32),))
            return db.execute('SELECT marker FROM desktop WHERE id=1').fetchone()[0]

    def throttle(self, db, identity):
        identity = digest(identity)
        with db:
            now = time()
            db.execute('DELETE FROM attempts WHERE expires<=?', (now,))
            db.execute('DELETE FROM sessions WHERE expires<=?', (now,))
            db.execute('DELETE FROM oauth WHERE expires<=?', (now,))
            total, own = db.execute('SELECT count(*),sum(identity=?) FROM attempts', (identity,)).fetchone()
            if total >= 80 or (own or 0) >= 8:
                raise Rejected('try_later', 429)
            db.execute('INSERT INTO attempts VALUES (?,?)', (identity, now+300))

    def password(self, db, action, data):
        email = email_address(data.get('email'))
        identity = 'email:' + email
        password = data.get('password')
        if not isinstance(password, str) or len(password) > 256 or not password:
            raise Rejected('invalid_password')
        if action == 'register' and len(password) < 15:
            raise Rejected('short_password')
        self.throttle(db, identity)
        row = db.execute('SELECT * FROM users WHERE identity=?', (identity,)).fetchone()
        salt = row['salt'] if row else secrets.token_bytes(16)
        with self.slots:
            key = password_hash(password, salt)
        if action == 'login':
            if not row or not compare_digest(key, row['password']):
                raise Rejected('invalid_login', 401)
        elif row:
            raise Rejected('registration_failed', 409)
        return identity, email, salt, key

    def start_google(self, db, origin, invite):
        if not self.google_enabled(origin):
            raise Rejected('google_unavailable', 503)
        self.throttle(db, 'oauth')
        state, browser, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip('=')
        with db:
            db.execute('INSERT INTO oauth VALUES (?,?,?,?,?,?)',
                       (digest(state), digest(browser), origin, verifier, invite, time()+600))
        callback = LOCAL_GOOGLE if origin == LOCAL_READER else origin
        args = dict(client_id=self.client, redirect_uri=callback+CALLBACK, state=state, response_type='code',
                    scope='openid email', code_challenge=challenge, code_challenge_method='S256',
                    prompt='select_account')
        return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(args), browser

    def take_google_state(self, db, origin, params, browser):
        if len(params.get('state', ())) != 1 or not browser or not self.google_enabled(origin):
            raise Rejected('google_failed')
        # Only the registered loopback callback can finish a 31982 request.
        # The return origin comes from the original request, never the URL.
        if origin == LOCAL_READER:
            raise Rejected('google_failed')
        alternate = LOCAL_READER if origin == LOCAL_GOOGLE else origin
        with db:
            row = db.execute("""DELETE FROM oauth WHERE state=? AND browser=? AND origin IN (?,?) AND expires>?
                                RETURNING verifier,invite,origin""",
                             (digest(params['state'][0]), digest(browser), origin, alternate, time())).fetchone()
        if not row:
            raise Rejected('google_failed')
        return row

    def finish_google(self, origin, params, row):
        if len(params.get('code', ())) != 1 or 'error' in params:
            raise Rejected('google_failed')
        token = google_request('oauth2.googleapis.com', '/token', fields=dict(
            code=params['code'][0], client_id=self.client, client_secret=self.secret,
            redirect_uri=origin+CALLBACK, grant_type='authorization_code', code_verifier=row['verifier']))
        profile = google_request('openidconnect.googleapis.com', '/v1/userinfo', access=token['access_token'])
        if profile.get('email_verified') is not True or not re.fullmatch(r'[!-~]{1,255}', profile['sub']):
            raise Rejected('google_failed')
        # The same displayed email must never connect an unverified password user to a Google account.
        return ('google:'+profile['sub'], email_address(profile['email']), None, None), row['invite']

    def issue(self, db, identity_info, prior, invite, registering=False):
        identity, email, salt, key = identity_info
        token = secrets.token_urlsafe(32)
        with db:
            db.execute('BEGIN IMMEDIATE')
            if invite and not db.execute('DELETE FROM invitations WHERE token=? AND expires>?',
                                         (invite, time())).rowcount:
                raise Rejected('setup_expired', 403)
            existing = db.execute('SELECT id FROM users WHERE identity=?', (identity,)).fetchone()
            if existing:
                if registering:
                    raise Rejected('registration_failed', 409)
                user = existing[0]
                db.execute('UPDATE users SET email=? WHERE id=?', (email, user))
            else:
                user = db.execute('INSERT INTO users(identity,email,salt,password) VALUES (?,?,?,?)',
                                  identity_info).lastrowid
            if invite:
                db.execute('DELETE FROM sessions WHERE user=?', (user,))
                db.execute('UPDATE users SET admin=1 WHERE id=?', (user,))
            db.execute('DELETE FROM sessions WHERE token=?', (digest(prior),))
            db.execute('INSERT INTO sessions VALUES (?,?,?)', (digest(token), user, time()+LIFETIME))
        return token

    @staticmethod
    def session_name(origin):
        return 'municipal_sid' if origin.startswith('https://') else 'municipal_local_sid'

    def local_admin_enabled(self, origin):
        return self.desk is not None and origin.startswith('http://127.0.0.1:')

    def reserve(self, feature, headers, origin, previous=None):
        ticket = read_cookie(headers, self.session_name(origin)+'_meter')
        return membership.reserve(self.db, feature, ticket, self.local_admin_enabled(origin), previous)

    def question_credential(self, headers, origin):
        """Validate the existing trial/session without charging a search or issuing cookies."""
        name = self.session_name(origin)
        ticket = read_cookie(headers, name+'_meter')
        if not ticket:  # The meter cookie is restricted to /context-api/.
            token = read_cookie(headers, name) or read_cookie(headers, name+'_trial')
            if not token:
                return None
            ticket = digest('meter:'+token)
        with closing(self.db()) as db:
            key = digest(ticket)
            access = db.execute('SELECT session FROM search_keys WHERE key=? AND expires>?',
                                (key,time())).fetchone()
            if not access:
                return None
            if not access['session']:
                return membership.subject_for(None, key)
            user = db.execute(membership.USER, (access['session'],time())).fetchone()
            if user and not (user['admin'] and self.local_admin_enabled(origin)):
                return membership.subject_for(user, key)

    @staticmethod
    def member_action(db, path, data, user, admin, post):
        if path == 'request-upgrade' and post:
            if not user:
                raise Rejected('sign_in', 401)
            if admin:
                raise Rejected('invalid_request')
            # A request is only an expression of interest, never a grant.
            with db:
                db.execute("INSERT OR IGNORE INTO memberships VALUES (?, 'requested')", (user['id'],))
            return {'ok': True}
        if not admin:
            raise Rejected('forbidden', 403 if user else 401)
        if path == 'members' and not post:
            rows = db.execute("""SELECT u.id,u.email,u.identity LIKE 'google:%' AS google,
                                 COALESCE(m.state,'free') AS state
                                 FROM users u LEFT JOIN memberships m ON u.id=m.user
                                 WHERE u.admin=0 ORDER BY m.state='requested' DESC,u.email,u.id""")
            return {'members':[dict(row) for row in rows]}
        if path != 'membership' or not post:
            raise Rejected('unknown_route', 404)
        target, plan = data.get('user'), data.get('plan')
        if type(target) is not int or plan not in ('paid','free'):
            raise Rejected('invalid_request')
        with db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM users WHERE id=? AND admin=0', (target,)).fetchone():
                raise Rejected('invalid_request')
            if plan == 'free':
                db.execute('DELETE FROM memberships WHERE user=?', (target,))
            else:
                db.execute("INSERT OR REPLACE INTO memberships VALUES (?, 'paid')", (target,))
        return {'ok': True}

    def dashboard(self, body):
        # Both resident views have the same dashboard. Preserve the inline script
        # bytes so their verified content-security policy still applies.
        extra = (b'<link rel="stylesheet" href="/_account/entry.css">'
                 b'<link rel="stylesheet" href="/_account/account.css">'
                 b'<script defer src="/_account/entry.js"></script>'
                 b'<script defer src="/_account/account.js"></script>')
        if self.activity:
            extra += b'<script defer src="/_account/activity.js"></script>'
        return body.replace(b'</head>', extra+b'</head>', 1).replace(
            b'</body>', (HERE/'account.html').read_bytes()+b'</body>', 1)

    def handle(self, request, origin):
        parsed = urlsplit(request.path)
        path = parsed.path.removeprefix(ROOT)
        secure = origin.startswith('https://')
        # The release gateway can offer accounts without mounting any local research operations.
        local = self.local_admin_enabled(origin)
        name = self.session_name(origin)
        old = read_cookie(request.headers, name)
        post = request.command == 'POST'

        def send(value, status=200, headers=()):
            return request.reply(status, json.dumps(value, ensure_ascii=False, allow_nan=False).encode(),
                                 [('Content-Type','application/json; charset=utf-8'), *headers])

        def access_headers(db, token, signed_in):
            now = int(time())
            token, ticket, expires = membership.key_for(db, token, signed_in, now)
            life = max(1,int(expires-now))
            headers = [cookie(name+'_meter', ticket, life, secure, '/context-api/')]
            if not signed_in:
                headers.append(cookie(name+'_trial', token, life, secure))
            return ticket, headers, expires

        def asset(file):
            return request.reply(200, file.read_bytes(), [('Content-Type', TYPES[file.suffix]+'; charset=utf-8'),
                                                          ('Content-Security-Policy', POLICY)])
        try:
            guide=local and origin==LOCAL_GOOGLE and re.fullmatch(
                r'guide/(current|before|after)/([a-z.-]*)',path)
            reader = local and origin == LOCAL_GOOGLE and re.fullmatch(r'reader/([a-z.-]*)', path)
            if reader and post:
                raise Rejected('unknown_route', 404)
            if parsed.query and parsed.path != CALLBACK and not (guide or reader):
                raise Rejected('unknown_route', 404)
            data = {}
            if post:
                if (request.headers.get_all('Origin') != [origin]
                        or request.headers.get_content_type() != 'application/json'):
                    raise Rejected('origin_required', 403)
                sizes = request.headers.get_all('Content-Length', [])
                if len(sizes) != 1 or not re.fullmatch(r'[1-9]\d{0,6}', sizes[0]) or int(sizes[0]) > (
                        2_000_000 if path == 'desk/review' else 8192):
                    raise Rejected('bad_size', 413)
                data = json.loads(request.rfile.read(int(sizes[0])))
                if not isinstance(data, dict):
                    raise Rejected('invalid_request')
            elif request.headers.get('Content-Length', '0') != '0':
                raise Rejected('invalid_request')
            elif not path:
                # Resolve legacy bookmarks, private setup fragments and Google returns
                # in the same tab without loading an intermediate account screen.
                return request.reply(200, b'<!doctype html><meta charset="utf-8">'
                                     b'<script src="/_account/entry.js"></script>'
                                     b'<a href="/progress-timeline/">Municipality Guide</a>',
                                     [('Content-Type','text/html; charset=utf-8'),
                                      ('Content-Security-Policy', POLICY)])
            elif path=='katzrin.js' and local and origin==LOCAL_GOOGLE:
                return asset(HERE/path)
            elif path in ('account.css', 'account.js', 'entry.js', 'entry.css'):
                return asset(HERE / path)
            elif path == 'activity.js' and self.activity:
                return asset(HERE / path)

            with closing(self.db()) as db:
                user = db.execute(membership.USER, (digest(old), time())).fetchone()
                admin = bool(local and user and user['admin'])
                if reader:
                    return guide_asset(request,reader[1],private=admin)
                if guide and not post:
                    if not admin:
                        raise Rejected('forbidden',403)
                    return guide_asset(request,guide[2])
                if path == 'activity' and post and self.activity:
                    event, item = site_activity.browser_event(data, request.server)
                    if not admin:
                        site = 'reader' if origin in request.server.reader_origins else 'classic'
                        if event == 'question':
                            if site != 'reader':
                                raise Rejected('invalid_request')
                            self.activity.question(request.server, origin, request.headers, item)
                        else:
                            self.activity.count(site, event, item)
                    return send(dict(ok=True))
                if local and path in ('logs','logs/') and request.command=='GET' and (
                        request.headers.get('Sec-Fetch-Dest')=='document' or
                        (not request.headers.get('Sec-Fetch-Dest') and 'text/html' in request.headers.get('Accept',''))):
                    # Only a browser navigation gets the account UI. Data and inspection
                    # requests still require an existing local administrator session.
                    if not admin or path=='logs':
                        target = 'logs/' if admin else '#logs'
                        return request.reply(303, headers=[('Location',ROOT+target)])
                if path.startswith('logs/') and local:
                    if not admin:
                        raise Rejected('forbidden', 403 if user else 401)
                    action = path[len('logs/'):]
                    log = request.server.operations
                    if not log:
                        raise Rejected('unavailable',503)
                    # Only an actual top-level navigation can issue an inspection
                    # token. Map scripts cannot obtain it with a same-origin fetch.
                    proof = hmac.digest(self._inspection_key,old.encode(),'sha256').hex()
                    if not post and not action:
                        token = proof if request.headers.get('Sec-Fetch-Dest')=='document' else ''
                        body = (HERE/'logs.html').read_bytes().replace(b'{{inspection}}',token.encode())
                        return request.reply(200,body,[('Content-Type','text/html; charset=utf-8'),
                             ('Content-Security-Policy',POLICY),('Cross-Origin-Opener-Policy','same-origin')])
                    if not post and action in ('logs.css','logs.js'):
                        return asset(HERE/action)
                    if post and action=='query':
                        import operation_log
                        source = data.pop('source',None)
                        operation_log.filters(data)
                        if source=='local':
                            return send(dict(log.query(data),source=source))
                        if source=='public':
                            from production_activity import public_operations
                            return send(public_operations(data))
                        if source=='agents':
                            import agent_history
                            return send(dict(agent_history.query(self.agent_root,self.desk,data),source=source))
                        raise Rejected('invalid_request')
                    if post and action=='inspect':
                        if (set(data)!={'trace'} or not isinstance(data['trace'],str) or
                            not re.fullmatch(r'[a-zA-Z0-9_-]{1,220}',data['trace']) or
                            not compare_digest(request.headers.get('X-Log-Inspection',''),proof)):
                            raise Rejected('forbidden',403)
                        import agent_history
                        try:
                            result = agent_history.query(self.agent_root,self.desk,{},data['trace'])
                        except PermissionError:
                            raise Rejected('protected',403)
                        log.audit(user['id'],data['trace'])
                        return send(result)
                    raise Rejected('unknown_route',404)
                if path.startswith('analytics/') and local:
                    if not admin:
                        raise Rejected('forbidden', 403 if user else 401)
                    action = path[len('analytics/'):]
                    if not post and action in ('', 'analytics.css', 'analytics.js'):
                        return asset(HERE / (action or 'analytics.html'))
                    if action == 'summary' and post:
                        source = data.get('source','local')
                        if source == 'public':
                            from production_activity import public_summary
                            return send(dict(public_summary(data['days'],data['site']),source='public'))
                        if source != 'local':
                            raise Rejected('invalid_request')
                        if self.activity is None:
                            raise Rejected('unavailable', 503)
                        result = self.activity.summary(data['days'], data['site'], db,
                                                       request.server, self.desk.catalog)
                        return send(dict(result,source='local'))
                    raise Rejected('unknown_route', 404)
                if path == 'session' and not post:
                    with db:
                        token = old if user else read_cookie(request.headers, name+'_trial')
                        ticket, headers, expires = access_headers(db, token, bool(user))
                        level = membership.tier(user, local)
                        subject = membership.subject_for(user, digest(ticket))
                        now = time()
                        quota = membership.allowance(db, 'ai_search', level, subject, now)
                        if user:
                            expires = min(expires, membership.midnight_after(now))
                        # A tab may have navigated away or lost the connection
                        # while another search still holds a provisional credit.
                        if db.execute('SELECT 1 FROM usage WHERE subject=? AND feature=? '
                                      'AND expires>? AND pending_until>? LIMIT 1',
                                      (subject, 'ai_search', now, now)).fetchone():
                            expires = min(expires, now + 1)
                    # Preserve the account JSON contract. The browser needs
                    # only the relative delay, independent of its local clock.
                    headers.append(('X-Account-Refresh-After', str(max(1, int(expires-now)+1))))
                    return send(dict(email=user['email'] if user else None, admin=admin,
                                     links=LINKS if admin else [], google=self.google_enabled(origin),
                                     tier=level, requested=bool(user and user['state']=='requested'),
                                     search=quota, limits=membership.LIMITS['ai_search']), headers=headers)
                if path in ('request-upgrade','members','membership'):
                    if not local and path != 'request-upgrade':
                        raise Rejected('unknown_route', 404)
                    return send(self.member_action(db, path, data, user, admin, post))
                if path in ('update-katzrin','katzrin-status','katzrin-reader','katzrin-review') and local:
                    if not admin:
                        raise Rejected('forbidden',403)
                    if path!='update-katzrin' and origin!=LOCAL_GOOGLE:
                        raise Rejected('unknown_route',404)
                    value,code=katzrin(path,data,post,request.server)
                    return send(value,code)
                if path == 'launcher' and not post and local:
                    return send(dict(instance=self.launcher_id()))
                if path == 'logout' and post:
                    with db:
                        db.execute('DELETE FROM sessions WHERE token=?', (digest(old),))
                        db.execute('DELETE FROM oauth WHERE browser=?',
                                   (digest(read_cookie(request.headers, name+'_oauth')),))
                    return send({'ok':True}, headers=[cookie(name, '', 0, secure),
                                                      cookie(name+'_oauth', '', 0, secure),
                                                      cookie(name+'_meter', '', 0, secure, '/context-api/')])
                if path in ('google', 'login', 'register') and post:
                    setup = data.get('setup')
                    if setup and (not local or not isinstance(setup, str)):
                        raise Rejected('setup_expired', 403)
                    invite = digest(setup) if setup else ''
                    if path == 'google':
                        url, browser = self.start_google(db, origin, invite)
                        return send(dict(url=url), headers=[cookie(name+'_oauth', browser, 600, secure)])
                    identity = self.password(db, path, data)
                    token = self.issue(db, identity, old, invite, path == 'register')
                    with db:
                        _, headers, _ = access_headers(db, token, True)
                    return send(dict(ok=True), headers=[cookie(name, token, LIFETIME, secure), *headers])
                if parsed.path == CALLBACK and request.command == 'GET':
                    headers = [cookie(name+'_oauth', '', 0, secure)]
                    target = ROOT
                    try:
                        params = parse_qs(parsed.query, max_num_fields=16)
                        row = self.take_google_state(db, origin, params, read_cookie(request.headers, name+'_oauth'))
                        if row['origin'] != origin:
                            target = LOCAL_READER + ROOT
                        identity, invite = self.finish_google(origin, params, row)
                        token = self.issue(db, identity, old, invite)
                        with db:
                            _, scoped, _ = access_headers(db, token, True)
                        headers.extend([*scoped, cookie(name, token, LIFETIME, secure), ('Location', target+'#signed-in')])
                    except (Rejected, KeyError, TypeError, OSError, HTTPException, ValueError):
                        request.outcome = 'google_failed'
                        headers.append(('Location', target+'#google_failed'))
                    return request.reply(303, headers=headers)

            if path.startswith('desk/') and local:
                if not admin:
                    if path == 'desk/' and not post:
                        return request.reply(303, headers=[('Location', ROOT+'#desk')])
                    raise Rejected('Administrator sign-in required.', 403 if user else 401)
                action = path[5:]
                if not post and action in ('', 'style.css', 'mark.svg', 'enrichment.js', 'enrichment.css'):
                    return asset(self.desk.web / (action or 'enrichment.html'))
                if post or action == 'status':
                    if getattr(request,'diagnostics',None):
                        import answer_timing
                        import operation_log
                        with answer_timing.request(None):
                            try:
                                return send(self.desk.action(action, data))
                            finally:
                                request.diagnostic_steps = operation_log.steps(answer_timing.summary())
                    return send(self.desk.action(action, data))
            raise Rejected('unknown_route', 404)
        except Rejected as error:
            return send(dict(error=str(error)), error.status)
        except (KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError, json.JSONDecodeError):
            return send(dict(error='invalid_request'), 400)
        except ValueError as error:
            return send(dict(error=str(error) if path.startswith('desk/') else 'invalid_request'), 400)
        except (OSError, HTTPException, sqlite3.Error):
            return send(dict(error='Operation interrupted. Refresh the job status before retrying.'
                             if path.startswith('desk/') else 'unavailable'), 503)

def katzrin(path,data,post,site):
    """The local account proxy owns the destination, method and owner credential."""
    if path=='katzrin-status' and not post:
        target='/content/katzrin-status'
    elif path=='update-katzrin' and post and not data:
        target='/update-katzrin'
    elif (path=='katzrin-review' and post and set(data)=={'action','case','edition'}
          and data['action'] in ('approve','rollback','open')
          and all(re.fullmatch('[0-9a-f]{64}',data[k]) for k in ('case','edition'))):
        target='/content/resident'
    elif (path=='katzrin-reader' and post and set(data)=={'side','search','view'}
          and data['side'] in ('current','before','after') and isinstance(data['search'],str)
          and len(data['search'])<=200 and (re.fullmatch('[0-9a-f]{64}',data['view'])
                 or data['view']==data['search']=='')):
        target='/content/katzrin-reader'
    else:
        raise Rejected('invalid_request')
    key=Path.home()/'Desktop/projects/DocSegmantation/runs/website-updates/owner.key'
    if key.is_symlink() or key.stat().st_mode & 0o077:
        raise Rejected('updates_unavailable',503)
    from http.client import HTTPConnection
    wait=4 if target in ('/update-katzrin','/content/resident') else 30
    with closing(HTTPConnection('127.0.0.1',32240,timeout=wait)) as conn:
        conn.request('POST' if post else 'GET',target,body=json.dumps(data).encode() if data else None,
                     headers={'Origin':'http://127.0.0.1:32240','X-Updates':'local',
                              'Content-Type':'application/json','X-Owner-Key':key.read_text().strip()})
        response=conn.getresponse()
        if response.status==409:
            raise Rejected('updates_busy',409)
        if response.status==202:
            return dict(started=True),202
        if response.status!=200:
            raise Rejected('updates_unavailable',503)
        value=json.load(response)
    if path=='katzrin-reader':
        # The served edition must actually contain the exact approved source bytes.
        for project in value.get('projects',[]):
            for question in project['questions']:
                for version in question['versions']:
                    for proof in version['proof']:
                        if site.citations.get(proof['doc'])!=proof['sha']:
                            raise Rejected('source_edition_changed',409)
    if path=='katzrin-status':
        restricted={i['sha']:i for i in value.get('items',[]) if i.get('held_pages')}
        if restricted:
            existing=json.loads(site.resources['/progress-timeline/reviewed.json'])
            for q in existing['questions']:
                for part in q['parts']:
                    for src in part.get('sources',[]):
                        item=restricted.get(src.get('sha'))
                        if item and set(src.get('pages',[])).intersection(item['held_pages']):
                            item.setdefault('historical',{})[q['id']]=q['title']
    return value,200


def guide_asset(request,name,*,private=True):
    """One mounted investigation view, backed by the local Reader and its source routes."""
    development=HERE.parents[2]
    unified=development/'municipal_unified'
    if not name:
        page=(unified/'index.html').read_text()
        for item in ('resident.css','unified.css','context.css','tracking.css','app.js'):
            page=page.replace('"/'+item+'"','"./'+item+'"')
        if private:
            page=page.replace('</head>','<script src="/_account/katzrin.js"></script></head>')
        connect = "" if private else "connect-src 'self' https://www.govmap.gov.il/api/search-service/autocomplete; "
        page=page.replace('http://127.0.0.1:31982/','/')
        return request.reply(200,page.encode(),[('Content-Type','text/html; charset=utf-8'),
            ('Content-Security-Policy',connect+"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")])
    if private and name in ('resident-guide.js','resident-guide.css'):
        file=HERE.parents[1]/'updates'/name
    elif name in ('resident.css','map.js','sources.js','broad.js','nearby.js'):
        file=development/'municipal_resident'/name
    elif re.fullmatch(r'(app|opening|toolbar|catalog|questions|question-views|account|layers|directory|desk|context|research|studies|markers|share|tracking)\.js|(desk|context|tracking|unified)\.css',name):
        file=unified/name
    else:
        raise Rejected('unknown_route',404)
    body=file.read_bytes()
    if name=='catalog.js' and private:
        # The offline index authenticates the published catalogue module as-is.
        # Only this admin view supplies a verified extension to its data loader.
        entry=b'resource("/progress-timeline/reviewed.json")'
        if body.count(entry)!=1:
            raise Rejected('catalogue_changed',409)
        body=body.replace(entry,b'window.localKatzrin.catalogue('+entry+b')')
    return request.reply(200,body,[('Content-Type',TYPES[file.suffix]+'; charset=utf-8')])
