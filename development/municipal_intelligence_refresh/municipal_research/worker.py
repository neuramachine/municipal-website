"""One fresh signed-in client per task. No generic provider switch or API fallback."""
from contextlib import contextmanager
import re
from pathlib import Path
import sys
from .contracts import encode,require

import json
from .permit import authorization,private,OWNER,check_current,file_sha

def preflight(client,spec):
    from .preflight.transport import capabilities
    receipt={}
    capabilities(client,receipt,spec['model'],spec['effort'])
    require(receipt['account_sha256']==spec['account_sha256'],'Signed-in account mismatch')

def sandbox(exe,folder,port):
    # No project, Keychain, ordinary home, shell child or direct outbound connections.
    # The signed permit fixes the port of the local HTTPS allowlist proxy.
    quote=lambda p:json.dumps(str(p))
    return ('(version 1)(deny default)(import "system.sb")(allow process-exec (literal '+quote(exe)+'))'
            '(allow sysctl-read)(allow mach-lookup (global-name "com.apple.system.logger"))'
            '(allow file-read* (subpath "/System") (subpath "/usr/lib") (subpath "/usr/share") '
            '(literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random") '
            '(literal '+quote(exe)+'))(allow file-read* file-write* (subpath '+quote(folder)+'))'
            '(allow network-outbound (remote tcp "localhost:'+str(port)+'"))')

def client_module():
    path=Path(__file__).resolve().parents[3]/'municipal_data/collection'
    sys.path.insert(0,str(path))
    try:
        import codex_plan
        require(Path(codex_plan.__file__).resolve()==path/'codex_plan.py' and
                Path(codex_plan.L.__file__).resolve()==path/'ledger.py','Wrong signed-in client')
        return codex_plan
    finally:
        sys.path.remove(str(path))

# The account registration, installation and isolated proxy stay fixed. Only the
# signed resident study has a separate, fixed model. No request supplies a model.
RESIDENT_MODEL=dict(model='gpt-6.3-astra',effort='medium')

def resident_assignment(scope):
    if 'resident_model' not in scope:
        return False
    require(scope['resident_model']==RESIDENT_MODEL and scope.get('workflow')=='stories' and
            scope.get('phase')=='discovery' and scope.get('mode')=='A' and
            scope.get('language')=='checked-English-to-Hebrew' and scope.get('desk') and
            scope.get('deliveries') and scope.get('story_profile'),'Unexpected resident model scope')
    return True

def registered_profile(name=None,*,resident=False):
    from .preflight import transport as t
    from .permit import registration
    record=json.loads(registration(name).read_bytes())
    spec=record['profile']
    require(re.fullmatch('[a-f0-9]{64}',spec['account_sha256']) and
            record['access']=='read-only' and spec['binary']==str(t.EXE) and
            (spec['binary_sha256'],spec['model'],spec['effort'])==(t.PIN,t.MODEL,t.EFFORT) and
            type(spec['proxy_port']) is int and 1024<=spec['proxy_port']<=65535,
            'Unqualified model, binary or proxy')
    auth=Path(record['login_file'])
    require(auth in (t.AUTH,OWNER/spec['account_sha256']/'auth.json'),'Unregistered sign-in location')
    if resident:
        require(name is not None,'An identified resident registration is required')
        spec=dict(spec,**RESIDENT_MODEL)
    return spec,private(auth)

class PermitTurn:
    """Revalidate the exact job just before the transport writes a single turn."""
    def __init__(self,root,job,scope,grant,check):
        self.root,self.job,self.scope,self.grant,self.check=root,job,scope,grant,check
        self.used=False
        self.validate()

    def validate(self):
        if self.used or not self.grant or self.grant!=authorization(self.root,self.job,self.scope):
            raise PermissionError('No signed-in execution grant')
        self.check()

    def authorize(self,receipt,args,cwd):
        self.validate()
        require(receipt['account_sha256']==self.grant['profile']['account_sha256'],
                'Signed-in account mismatch')
        self.used=True

@contextmanager
def _startup(receipt,gate=None,*,profile=None,resident=False):
    from .preflight import transport as t
    if gate is not None:
        require(type(gate) is PermitTurn and profile is None and not resident,'Unexpected job override')
        profile=gate.grant['binding'].get('story_profile')
        resident=resident_assignment(gate.scope)
    spec,auth=registered_profile(profile,resident=True) if resident else (
        registered_profile(profile) if profile is not None else registered_profile())
    if gate is not None:
        require(type(gate) is PermitTurn and spec==gate.grant['profile'],'Different signed profile')
    check=gate.check if gate is not None else lambda:None
    with t.session(receipt,check,gate=gate,auth=auth,port=spec['proxy_port'],resident=resident) as (client,cwd):
        require(receipt['account_sha256']==spec['account_sha256'],'Signed-in account mismatch')
        check()
        yield client,cwd

def verify_startup(receipt,*,profile=None,resident=False):
    """Identical startup to clean_session, with no turn capability or user material."""
    with _startup(receipt,profile=profile,resident=resident) as (client,cwd):
        receipt['stage']='empty thread'
        client.call('thread/start',dict(cwd=str(cwd),baseInstructions='No tools. No actions.'))
    require(not receipt['submitted'] and 'denied' not in receipt['egress'] and receipt['removed'] and receipt['exit_code']==0 and
            'turn/start' not in receipt['rpc'],'Invalid startup probe')
    receipt['stage']='startup verified'

@contextmanager
def clean_session(root,job,scope,grant,check):
    gate=PermitTurn(root,job,scope,grant,check)
    receipt={}
    with _startup(receipt,gate) as (client,cwd):
        yield client,cwd

def invoke(client,cwd,spec,packet,images,rules,schema,receipt):
    request=[dict(type='text',text=encode(packet))]
    for handle,pixels in images.items():
        require(handle.isalnum() and len(handle)<=24,'Invalid attachment handle')
        path=cwd/(handle+'.png')
        path.write_bytes(pixels)
        request.extend([dict(type='text',text=handle),dict(type='localImage',path=str(path))])
    # Capture the actual turn identifier as soon as the server acknowledges submission.
    call=client.call
    if hasattr(client,'read'):
        read=client.read
        def bounded_read():
            message=read()
            method=message.get('method')
            params=message.get('params') or {}
            if method in ('item/started','item/completed'):
                require(params['item']['type'] in ('userMessage','agentMessage','reasoning','plan'),
                        'Unexpected tool or external context')
            if method=='thread/tokenUsage/updated':
                receipt('usage',params['tokenUsage']['total'])
            return message
        client.read=bounded_read
    def registered(method,args):
        if method=='turn/start':
            receipt('dispatch',packet['assignment'])
        result=call(method,args)
        if method=='thread/start':
            require(result.get('modelProvider')=='openai' and result.get('model')==spec['model'],
                    'Unexpected model or provider')
        if method=='turn/start':
            receipt('turn',result['turn']['id'])
        return result
    client.call=registered
    response,usage=client.turn(str(cwd),dict(model=spec['model'],effort=spec['effort'],serviceTier='default'),
        request,rules=rules,schema=schema,before_turn=lambda t:receipt('thread',t),raw=True)
    return response,usage

def signed_in(root,job,scope,grant,packet,images,rules,schema,check,receipt):
    check_current(grant)
    check()
    with clean_session(root,job,scope,grant,check) as (client,cwd):
        permit=grant['profile']
        return invoke(client,cwd,permit,packet,images,rules,schema,receipt)

def reserve(packet,images,rules,schema):
    """Conservative local admission estimate. The client does not offer a hard total-token cap."""
    text=len((encode(packet)+rules+encode(schema)).encode())
    pixels=0
    for raw in images.values():
        require(raw.startswith(b'\x89PNG\r\n\x1a\n'),'Invalid original')
        w,h=(int.from_bytes(raw[n:n+4],'big') for n in (16,20))
        pixels+=1024+2048*((w*h+999999)//1000000)
    return text+pixels+8192
