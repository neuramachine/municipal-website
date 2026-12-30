"""Single-case signed-in transport. No credentials, URLs or inference content in the proxy log."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import json
import os
import pwd
import re
import select
import socket
import socketserver
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread,Lock,Event

from .. import worker
from ..contracts import require
from ..permit import private,file_sha

BASE=Path(__file__).resolve().parents[4]/'runs/website-updates/phase6c2'
EXE=Path('/Applications/Codex.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex')
PIN='f1216cc853fff4bb8a82febef6aa2b6f5569741df1d35fd69c778127b9e1e268'
MODEL='gpt-6.2-sol'
EFFORT='low'
AUTH=Path(pwd.getpwuid(os.getuid()).pw_dir)/'.codex/auth.json'
FLAGS=('apps plugins multi_agent shell_tool unified_exec in_app_browser memories hooks browser_use '
       'browser_use_external computer_use external_agent_memory_import image_generation view_image '
       'remote_plugin mcp_connection_sharing daemon_auto_start daemon_updates unbounded_connection_retries '
       'system_proxy_fallback shell_snapshot goals statsig_gates sleep_tool').split()

class Tunnel(socketserver.StreamRequestHandler):
    # A tunnel only. No local CA, TLS termination, request archives or authorization header inspection.
    rbufsize=0
    def handle(self):
        self.connection.settimeout(8)
        head=self.rfile.readline(512).split()
        hosts={b'chatgpt.com:443':'chatgpt.com'}
        if len(head)!=3 or head[0]!=b'CONNECT' or head[1] not in hosts:
            self.server.events.append('denied')
            self.wfile.write(b'HTTP/1.1 403 Forbidden\r\n\r\n')
            return
        for _ in range(30):
            if self.rfile.readline(2048) in (b'\r\n',b'\n'):
                break
        else:
            return
        host=hosts[head[1]]
        self.server.events.append(host)
        try:
            if self.server.fence.blocked:
                self.server.fence.waiting.set()
                self.server.fence.done.wait(15)
                return
            with socket.create_connection((host,443),timeout=12) as remote:
                traffic={'out':0,'in':0}
                self.server.events.append(traffic)
                self.wfile.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                while not self.server.stopping:
                    ready,_,_=select.select([self.connection,remote],[],[],0.5)
                    for src in ready:
                        traffic['last_side']='client' if src==self.connection else 'upstream'
                        data=src.recv(65536)
                        traffic['out' if src==self.connection else 'in']+=len(data)
                        if not data:
                            return
                        if src==self.connection:
                            fence=self.server.fence
                            with fence.lock:
                                if not fence.blocked:
                                    remote.sendall(data)
                                    fence.sent+=len(data)
                                    continue
                            fence.waiting.set()
                            fence.done.wait(15)
                            return
                        self.connection.sendall(data)
        except OSError as e:
            self.server.events.append('socket-'+str(e.errno))

class Local(socketserver.ThreadingTCPServer):
    allow_reuse_address=True  # Rebind the operator port after closing the preceding assignment.
    daemon_threads=True
    stopping=False
    def handle_error(self,*args):
        self.events.append('connection closed')

class Fence:
    # The interrupt check holds outbound bytes before they can reach the provider.
    def __init__(self):
        self.sent=0
        self.blocked=False
        self.lock=Lock()
        self.waiting=Event()
        self.done=Event()

    def close(self):
        with self.lock:
            self.blocked=True
            return self.sent

@contextmanager
def tunnel(events,fence=None,*,port=0):
    with Local(('127.0.0.1',port),Tunnel) as server:
        server.events=events
        server.fence=fence or Fence()
        t=Thread(target=server.serve_forever,args=(0.1,),daemon=True)
        t.start()
        try:
            yield server.server_address[1]
        finally:
            server.stopping=True
            server.fence.done.set()
            server.shutdown()
            t.join()

def profile(exe,folder,port,auth=AUTH):
    # Allow only the selected login file, read-only. Parent paths need stat, never listing.
    parents=set(folder.parents)|set(auth.parents)
    meta=' '.join('(literal '+json.dumps(str(p))+')' for p in sorted(parents))
    return worker.sandbox(exe,folder,port)+'(allow file-read-metadata '+meta+')'+(
        '(allow file-read* (literal '+json.dumps(str(auth))+'))'
        '(allow file-read* (literal "/private/etc/ssl/cert.pem"))'
        '(allow mach-lookup (global-name "com.apple.trustd.agent") (global-name "com.apple.trustd"))')

def arguments(effort=EFFORT):
    args=[str(EXE),'app-server','--listen','stdio://','--forced-login-method','chatgpt']
    for config in ('web_search="disabled"','mcp_servers={}','model_provider="openai"',
                   'cli_auth_credentials_store="file"','project_doc_max_bytes=0','analytics.enabled=false',
                   f'model_reasoning_effort="{effort}"','service_tier="default"','check_for_update_on_startup=false'):
        args+=['-c',config]
    for flag in FLAGS:
        args+=['--disable',flag]
    return args

def isolate(params,model=MODEL,effort=EFFORT):
    return dict(params,ephemeral=True,isolatedDynamicTools=True,dynamicTools=[],environments=[],
                developerInstructions='Only the supplied task. No tools, external context or actions.',
                approvalPolicy='never',sandbox='read-only',
                model=model,modelProvider='openai',allowProviderModelFallback=False,serviceTier='default',
                config={'project_doc_max_bytes':0,'web_search':'disabled','model_reasoning_effort':effort})

def examined(reply,cwd):
    thread=reply['thread']
    return dict(model=reply.get('model'),provider=reply.get('modelProvider'),effort=reply.get('reasoningEffort'),
                tier=reply.get('serviceTier'),isolated=reply.get('isolatedDynamicTools'),ephemeral=thread.get('ephemeral'),
                context_empty=not any(thread.get(k) for k in ('turns','parentThreadId','forkedFromId','path')),
                instructions=len(reply.get('instructionSources',['missing'])),cwd_match=reply['cwd']==str(cwd),
                roots_local='runtimeWorkspaceRoots' in reply and all(Path(p)==cwd for p in reply['runtimeWorkspaceRoots']),
                read_only=reply['sandbox'].get('type')=='readOnly' and not reply['sandbox'].get('networkAccess'),
                approvals=reply.get('approvalPolicy'),id=thread['id'])

def require_isolated(r,model=MODEL,effort=EFFORT):
    require(r['model']==model and r['provider']=='openai' and r['effort']==effort and r['tier'] in (None,'default')
            and r['isolated'] is True and r['ephemeral'] is True and r['instructions']==0
            and all(r[k] for k in ('context_empty','cwd_match','roots_local','read_only'))
            and r['approvals']=='never','Unverified thread isolation or model')

def capabilities(client,receipt,model=MODEL,effort=EFFORT):
    account=client.call('account/read',dict(refreshToken=False)).get('account') or {}
    require(account.get('type')=='chatgpt' and account.get('email'),'Signed-in ChatGPT account required')
    receipt.update(account_type='chatgpt',account_sha256=sha256(account['email'].strip().casefold().encode()).hexdigest())
    result=client.call('model/list',dict(includeHidden=False))
    models=[m for m in result['data'] if not m.get('hidden') and m.get('model')==model]
    receipt['available']=len(models)==1
    if models:
        m=models[0]
        receipt['image_capable']='image' in m.get('inputModalities',[])
        receipt['effort_available']=any(x['reasoningEffort']==effort for x in m['supportedReasoningEfforts'])
    require(receipt['available'] and receipt['image_capable'] and receipt['effort_available'],'Required image model or effort unavailable')

def provider_notice(params,receipt,*,active_turn=None,allow=False,observe_throttle=False):
    """Observe a client's existing stream. Never send a request or accept text from an error."""
    err=params.get('error') or {}
    kind=err.get('codexErrorInfo')
    code=next(iter(kind),None) if isinstance(kind,dict) else kind
    info=kind.get(code) if isinstance(kind,dict) else None
    status=info.get('httpStatusCode') if isinstance(info,dict) else None
    # Do not retain exception text. It may contain request URLs, account or document data.
    code=code if isinstance(code,str) and code.isascii() and code.isalnum() and len(code)<55 else None
    status=status if type(status) is int and 100<=status<=599 else None
    reconnect=params.get('willRetry') is True
    msg=str(err.get('message','')).lower()
    hint=any(k in msg for k in ('reconnecting','response stream','connection reset','connection failed'))
    entry={'code':code,'status':status,'will_retry':reconnect,'connection_notice':hint}
    # Retain the native retry counter when advertised, never the error text.
    attempt=re.search(r'\breconnecting\W+(\d{1,3})\s*/\s*(\d{1,3})\b',msg)
    if attempt and 0<int(attempt[1])<=int(attempt[2]):
        entry.update(retry_attempt=int(attempt[1]),retry_limit=int(attempt[2]))
    reconnecting_stream=False
    if status in (403,429):
        # Keep only diagnostic categories, never raw error strings or request IDs.
        details=str(err.get('additionalDetails') or '')[:8192].lower()
        diagnostic=msg[:1024]+'\n'+details
        if status==403:
            entry['tunnel_denial_seen']='denied' in receipt.get('egress',())
            entry['indicators']=[k for k in ('forbidden','cloudflare','cf-ray','challenge',
                'access denied','access_denied','permission','blocked','unsupported_country','token_expired',
                'invalid_token','workspace','model_not_found','insufficient_quota','invalid_api_key',
                'usage_limit_reached','account_deactivated','billing_hard_limit_reached') if k in diagnostic]
        entry['limits']=[name for name in ('rate_limit_exceeded','usage_limit_reached',
                         'usage_limit_exceeded','insufficient_quota','credit_balance_exhausted',
                         'organization_spend_limit_exceeded','server_is_overloaded','model_overloaded',
                         'slow_down')
                         if name in diagnostic or name.replace('_',' ') in diagnostic]
        match=re.search(r'(?im)^retry-after:[ \t]*([0-9]{1,6})[ \t]*\r?$',diagnostic)
        if match and 0<int(match[1])<=86400:
            entry['retry_after_seconds']=int(match[1])
        # Bare Forbidden and an edge request ID can accompany a native reconnect.
        # A local denial, access failure or provider wait instruction still stops us.
        denied=(entry.get('tunnel_denial_seen') or
                set(entry.get('indicators',()))-{'forbidden','cloudflare','cf-ray'})
        limits=set(entry['limits'])
        if status==403:
            limits.difference_update(('rate_limit_exceeded','server_is_overloaded','model_overloaded','slow_down'))
        reconnecting_stream=((status==403 or observe_throttle) and not denied
                             and code in ('responseStreamConnectionFailed','responseStreamDisconnected')
                             and not limits and 'retry-after' not in diagnostic
                             and 'retry_after' not in diagnostic
                             and not re.search(r'x-should-retry\s*:\s*false',diagnostic))
    events=receipt.setdefault('client_notices',[])
    events.append(entry)
    transient=code in ('responseStreamConnectionFailed','responseStreamDisconnected','httpConnectionFailed')
    same=active_turn and params.get('turnId')==active_turn and params.get('threadId')==receipt.get('thread',{}).get('id')
    # Only observe native backoff on the existing turn, within its original
    # deadline. Bound even repeated or missing client counters.
    if status in (403,429):
        permitted=reconnecting_stream and len(events)<=min(5,entry.get('retry_limit',5))
    else:
        permitted=(len(events)<=2 and status not in (400,401,402,404,409)
                   and (transient or (hint and code in (None,'other'))))
    return bool(allow and same and receipt.get('submitted') and reconnect and permitted and not receipt.get('terminal')
                and not receipt.get('usage_seen') and not receipt.get('answer_seen'))

@contextmanager
def session(receipt,check,*,gate=None,auth=AUTH,port=0,resident=False):
    if gate is not None:
        require(resident==(type(gate) is worker.PermitTurn and worker.resident_assignment(gate.scope)),
                'Different signed transport profile')
    model,effort=(worker.RESIDENT_MODEL['model'],worker.RESIDENT_MODEL['effort']) if resident else (MODEL,EFFORT)
    api=worker.client_module()
    require(file_sha(EXE)==PIN,'Unexpected installed binary')
    credentials=json.loads(private(auth).read_bytes())
    require(credentials.get('auth_mode')=='chatgpt' and not credentials.get('OPENAI_API_KEY'),
            'Expected a file-backed ChatGPT sign-in without API credentials')
    del credentials
    receipt.update(binary=PIN,model=model,effort=effort,egress=[],submitted=False)
    @contextmanager
    def temporary():
        tmp=TemporaryDirectory()
        path=Path(tmp.name).resolve()
        try:
            yield tmp.name
        finally:
            tmp.cleanup()
            receipt['closed']='exit_code' in receipt
            receipt['removed']=not path.exists()
    fence=Fence()
    with temporary() as tmp,tunnel(receipt['egress'],fence,port=port) as port:
        folder=Path(tmp).resolve()
        home,cwd=folder/'profile',folder/'packet'
        for path in [home,cwd]:
            path.mkdir(mode=0o700)
        (home/'auth.json').symlink_to(auth)
        env=dict(HOME=str(folder),CODEX_HOME=str(home),TMPDIR=str(folder),PATH='/usr/bin:/bin',
                 HTTPS_PROXY='http://127.0.0.1:'+str(port),LANG='en_US.UTF-8',
                 SSL_CERT_FILE='/private/etc/ssl/cert.pem',CODEX_CA_CERTIFICATE='/private/etc/ssl/cert.pem')
        cmd=['/usr/bin/sandbox-exec','-p',profile(EXE,folder,port,auth),*arguments(effort)]
        with subprocess.Popen(cmd,cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,bufsize=0,start_new_session=True) as proc:
            errors=[]
            def drain():
                for line in proc.stderr:
                    # Retain only recognized setup failure categories.
                    for key in [b'Operation not permitted',b'Permission denied',b'Unknown feature',
                                b'certificate',b'issuer',b'401',b'403',b'forbidden',b'tls',b'dns',
                                b'not supported',b'Unable to',b'failed to',b'error:',b'dyld',b'panic']:
                        if key.lower() in line.lower() and key.decode() not in errors:
                            errors.append(key.decode())
            t=Thread(target=drain,daemon=True)
            t.start()
            try:
                client=api.Client(proc,check)
                if gate is None:
                    # Probe mode is restricted at the wire, including direct send/write calls.
                    write=client.write
                    def diagnostic(message):
                        method=message.get('method')
                        require(method in ('initialize','initialized','config/read','account/read',
                                'model/list','thread/loaded/list','thread/start','account/rateLimits/read'),
                                'Startup check only')
                        if method=='account/rateLimits/read':
                            require(message.get('params')=={'excludeResetCreditDetails':True},
                                    'Account status only')
                        receipt.setdefault('rpc',[]).append(method)
                        write(message)
                    client.write=diagnostic
                base_call=client.call
                raw_read=client.read
                def classified():
                    msg=raw_read()
                    if 'error' in msg:
                        err=msg['error'] or {}
                        reason=str(err.get('message','')).lower()
                        tags=('isolated','instructions','tools','failed','workspace','login','permission',
                              'unsupported','invalid','refresh','auth','model','expired','provider',
                              'network','certificate','account','unauthorized','token','config')
                        receipt['rpc_error']=dict(code=err.get('code'),categories=[t for t in tags if t in reason],
                                                   length=len(reason))
                    if msg.get('method')=='error':
                        enabled=(type(gate) is worker.PermitTurn and
                                 gate.scope.get('observe_connection',gate.scope.get('workflow')!='stories') is True)
                        editorial=bool(enabled and gate.scope.get('workflow')=='stories'
                                       and gate.scope.get('desk') and gate.scope.get('deliveries'))
                        if provider_notice(msg.get('params',{}),receipt,active_turn=getattr(client,'review_turn',None),
                                           allow=enabled,observe_throttle=editorial):
                            check()
                            return msg
                        if receipt['client_notices'][-1].get('status')==403:
                            receipt['unexpected']='error'
                            receipt['will_retry']=bool(msg.get('params',{}).get('willRetry'))
                            raise ValueError('HTTP 403 during signed-in research. No answer confirmed.')
                    if msg.get('method') in ('model/rerouted','item/tool/call','error'):
                        receipt['unexpected']=msg['method']
                        if msg['method']=='error':
                            receipt['will_retry']=bool(msg.get('params',{}).get('willRetry'))
                        raise ValueError('Unexpected provider event')
                    if msg.get('method')=='thread/tokenUsage/updated':
                        receipt['usage_seen']=True
                    if msg.get('method')=='turn/completed':
                        turn=msg['params']['turn']
                        receipt.update(completed_id=turn['id'],terminal=turn['status'])
                    if msg.get('method') in ('item/started','item/completed'):
                        typ=msg['params']['item']['type']
                        if typ in ('agentMessage','reasoning'):
                            receipt['answer_seen']=True
                        require(typ in ('userMessage','agentMessage','reasoning','plan'),'Tool or external context')
                        receipt.setdefault('observed',[]).append(typ)
                    return msg
                client.read=classified
                client.fence=fence
                def call(method,args):
                    if method=='thread/start':
                        require('thread' not in receipt and not args.get('dynamicTools'),'Single clean thread only')
                        result=base_call(method,isolate(args,model,effort))
                        receipt['thread']=examined(result,cwd)
                        require_isolated(receipt['thread'],model,effort)
                        return result
                    if method=='turn/start':
                        require(gate and not receipt['submitted'],'Discovery cannot dispatch')
                        require_isolated(receipt['thread'],model,effort)
                        require(args['effort']==effort and args.get('model',model)==model
                                and args['threadId']==receipt['thread']['id'],'Unapproved turn')
                        if type(gate) is not worker.PermitTurn:
                            from .live import Ticket
                            require(type(gate) is Ticket,'Execution authorization required')
                        gate.authorize(receipt,args,cwd)
                        receipt['submitted']=True
                    return base_call(method,args)
                client.call=call
                receipt['stage']='initialize'
                result=client.call('initialize',dict(clientInfo=dict(name='municipal_research',version='3',
                            title='Municipal research'),capabilities=dict(experimentalApi=True)))
                client.send('initialized',{},False)
                receipt['initialized']=True
                receipt['stage']='account and model'
                capabilities(client,receipt,model,effort)
                receipt['stage']='settings'
                cfg=client.call('config/read',dict(cwd=str(cwd),includeLayers=False))['config']
                receipt['settings']=dict(blocked=[k for k in FLAGS if cfg.get('features',{}).get(k) is False],
                    web=cfg.get('web_search'),servers=len(cfg.get('mcp_servers') or {}))
                require(receipt['settings']==dict(blocked=FLAGS,web='disabled',servers=0),'Unverified feature settings')
                receipt['stage']='loaded contexts'
                existing=client.call('thread/loaded/list',{'limit':1})
                require(not existing['data'],'Non-empty initial process')
                receipt.update(empty_process=True,stage='ready')
                yield client,cwd
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                t.join(2)
                receipt.update(exit_code=proc.returncode,diagnostics=errors)

def allowance(profile):
    """Read the registered worker's account status without opening a thread or sending user data."""
    receipt={}
    with worker._startup(receipt,profile=profile) as (client,_):
        data=client.call('account/rateLimits/read',dict(excludeResetCreditDetails=True))
    require(receipt['removed'] and receipt['exit_code']==0 and not receipt['submitted']
            and not set(receipt['rpc']) & {'thread/start','turn/start'} and 'denied' not in receipt['egress'],
            'Invalid status probe')
    allowed=data.get('ordinaryUsageAllowed')
    bucket=data.get('rateLimits') or {}
    # Do not use displayed percentages as a dispatch authorization.
    return dict(available=receipt['model'],ordinaryUsageAllowed=allowed if type(allowed) is bool else None,
                spendControlReached=bucket.get('spendControlReached') is True,
                reportedLimit=bucket.get('rateLimitReachedType') is not None,
                submitted=False,methods=receipt['rpc'],closed=True)

def discover(path):
    r={'inference':False}
    try:
        with session(r,lambda:None) as (client,cwd):
            r['stage']='empty thread'
            client.call('thread/start',dict(cwd=str(cwd),baseInstructions='No tools. No actions.'))
            r['stage']='capabilities confirmed'
    except Exception as e:
        r['error']=type(e).__name__
        if isinstance(e,(ValueError,TimeoutError)):
            r['reason']=str(e)[:125]
    finally:
        with path.open('x') as f:
            json.dump(r,f,indent=2)
    print({k:v for k,v in r.items() if k!='account_sha256'})

