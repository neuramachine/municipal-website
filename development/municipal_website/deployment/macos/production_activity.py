"""Private counters and bounded operational metadata on the hosting Mac."""
from contextlib import closing, contextmanager, nullcontext
import ctypes
from datetime import datetime
import grp
import json
import os
from pathlib import Path
import pwd
import re
import socket
from socketserver import StreamRequestHandler, UnixStreamServer
import sqlite3
import stat
from tempfile import NamedTemporaryFile
from threading import Thread
from types import SimpleNamespace

import site_activity

SOCKET = Path('/private/tmp/org.neuramachine.katzrin.analytics.sock')
SCRIPT = Path(__file__).with_name('activity.js')
MAX_REPLY = 1_000_000


def copy_database(source, destination):
    """Consistent SQLite snapshot. Publish only a checked copy, never overwrite."""
    with NamedTemporaryFile(dir=destination.parent, prefix='.activity-') as tmp:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src, \
             closing(sqlite3.connect(tmp.name)) as db:
            src.backup(db)
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise sqlite3.DatabaseError('Activity snapshot integrity check failed')
            db.execute('SELECT day,site,event,item,n,elapsed_ms FROM counts LIMIT 1')
            if not db.execute('SELECT started FROM collection WHERE id=1').fetchone():
                raise sqlite3.DatabaseError('Missing analytics start date')
        os.link(tmp.name, destination)


def backup(path, kind):
    directory = path.parent/'activity-backups'
    directory.mkdir(mode=0o700, exist_ok=True)
    name = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    copy_database(path, directory/f'{kind}-{name}.sqlite3')
    keep = 7 if kind == 'daily' else 3
    for old in sorted(directory.glob(f'{kind}-*.sqlite3'), reverse=True)[keep:]:
        old.unlink()


class PublicActivity(site_activity.Activity):
    def __init__(self, root):
        directory = root/'state/accounts'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory/'activity.sqlite3'
        if path.exists():
            backup(path,'startup')
        elif any((directory/'activity-backups').glob('*.sqlite3')):
            raise RuntimeError('Missing production counters. Restore a verified snapshot before starting.')
        super().__init__(directory)
        self.last_day = site_activity.today()

    def maintain(self):
        day = site_activity.today()
        if day != self.last_day:
            backup(self.path,'daily')
            with closing(self.connect()) as db, db:
                self.prune(db,day)
            self.last_day = day

    def handle(self, request, origin, reader):
        """Write-only browser actions also work when public accounts are disabled."""
        if request.path == '/_account/activity.js' and request.command in ('GET','HEAD'):
            return request.reply(200,SCRIPT.read_bytes(),[('Content-Type','text/javascript; charset=utf-8')])
        if request.path != '/_account/activity' or request.command != 'POST':
            return request.reply(404)
        if (request.headers.get_all('Origin') != [origin] or
                request.headers.get_content_type() != 'application/json'):
            return request.reply(403)
        sizes = request.headers.get_all('Content-Length', [])
        if len(sizes)!=1 or not re.fullmatch(r'[1-9]\d{0,3}',sizes[0]) or int(sizes[0])>1024:
            return request.reply(413)
        try:
            data = json.loads(request.rfile.read(int(sizes[0])))
            if not isinstance(data,dict):
                return request.reply(400)
            event, item = site_activity.browser_event(data,request.server)
            if event == 'question':
                if not reader:
                    return request.reply(400)
                self.question(request.server,origin,request.headers,item)
            else:
                self.count('reader' if reader else 'classic',event,item)
        except (TypeError,ValueError):
            return request.reply(400)
        except sqlite3.Error:
            return request.reply(503)
        return request.reply(204)


def peer_uid(conn):
    # macOS supplies the identity of the connected process, independent of
    # filenames, HTTP headers or anything the caller sends over the socket.
    uid, gid = ctypes.c_uint(), ctypes.c_uint()
    if ctypes.CDLL(None).getpeereid(conn.fileno(),ctypes.byref(uid),ctypes.byref(gid)):
        raise OSError('Cannot identify local peer')
    return uid.value


def mac_admin(uid):
    user = pwd.getpwuid(uid)
    return grp.getgrnam('admin').gr_gid in os.getgrouplist(user.pw_name,user.pw_gid)


class SummaryRequest(StreamRequestHandler):
    timeout = 3

    def handle(self):
        try:
            if not mac_admin(peer_uid(self.request)):
                return
            filters = json.loads(self.rfile.readline(2048))
            if not isinstance(filters,dict):
                return
            gateway = self.server.gateway
            if set(filters)=={'operations'}:
                if gateway.operations and gateway.public_log:
                    result = gateway.operations.query(filters['operations'])
                    self.wfile.write(json.dumps(dict(result,source='public')).encode())
                return
            days, site = filters['days'],filters['site']
            accounts = closing(gateway.accounts.db()) if gateway.accounts else nullcontext()
            with accounts as db:
                result = gateway.public_activity.summary(days,site,db,gateway,self.server.catalog)
            self.wfile.write(json.dumps(result,ensure_ascii=False).encode())
        except (KeyError,TypeError,ValueError,OSError,sqlite3.Error):
            return


@contextmanager
def serve(gateway, resident, address=SOCKET):
    # Cache only the approved names. Each day's first selection retains its labels.
    with closing(sqlite3.connect((resident/'corpus.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        rows = {key:{'title':title} for key,title in db.execute(
            "SELECT id,json_extract(metadata_json,'$.catalog_title') FROM documents")}
    gateway.public_activity.edition = site_activity.record_details(gateway)
    gateway.public_activity.edition.update({('source',k):(r['title'],[]) for k,r in rows.items()})
    if address.exists() or address.is_symlink():
        info = address.lstat()
        if info.st_uid != os.geteuid() or not stat.S_ISSOCK(info.st_mode):
            raise OSError('Unexpected analytics socket owner or type')
        address.unlink()
    with UnixStreamServer(str(address),SummaryRequest) as server:
        server.gateway = gateway
        server.catalog = SimpleNamespace(rows=rows)
        # The dedicated service has no shared group with the desktop. Both ends
        # authenticate the peer before transmitting the request or any totals.
        try:
            address.chmod(0o666)
            thread = Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()
        finally:
            address.unlink(missing_ok=True)


def public_summary(days, site, address=SOCKET):
    return _read_public(dict(days=days,site=site),address)


def public_operations(filters,address=SOCKET):
    result = _read_public(dict(operations=filters),address)
    if not isinstance(result,dict) or result.get('source')!='public' or 'rows' not in result:
        raise OSError('Public logs unavailable')
    return result


def _read_public(filters,address):
    try:
        service_uid = pwd.getpwnam('_katzrin').pw_uid
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
            conn.settimeout(5)
            conn.connect(str(address))
            if peer_uid(conn) != service_uid:
                raise OSError('Unexpected analytics service')
            conn.sendall(json.dumps(filters).encode()+b'\n')
            with conn.makefile('rb') as stream:
                raw = stream.read(MAX_REPLY+1)
            if len(raw)>MAX_REPLY:
                raise ValueError('Invalid analytics response')
            return json.loads(raw)
    except (OSError,KeyError,ValueError) as error:
        raise OSError('Public analytics unavailable') from error


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Restore a verified analytics snapshot into a missing database.')
    parser.add_argument('--restore',required=True,type=Path)
    args = parser.parse_args()
    source = args.restore.resolve(strict=True)
    if source.parent.name != 'activity-backups' or not re.fullmatch(r'(daily|startup)-[0-9-]+\.sqlite3',source.name):
        parser.error('Choose an analytics backup from the activity-backups directory.')
    target = source.parent.parent/'activity.sqlite3'
    if target.exists() or any(target.parent.glob('activity.sqlite3-*')):
        parser.error('Preserve the existing database and journal files before restoring.')
    copy_database(source,target)
    print('Restored and checked',target)
