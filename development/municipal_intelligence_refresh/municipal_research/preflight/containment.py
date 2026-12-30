"""Non-inference boundary checks with random sentinels. No attempts to read user files."""
import json
from pathlib import Path
import secrets
import socket
import subprocess
from tempfile import TemporaryDirectory
from .transport import BASE,profile,tunnel,require

def check():
    report=dict(egress=[])
    with TemporaryDirectory() as tmp,tunnel(report['egress']) as port,socket.socket() as target:
        folder=Path(tmp).resolve()/'worker'
        folder.mkdir()
        visible=folder/'visible'
        visible.write_text(secrets.token_hex(12))
        def run(program,*args):
            return subprocess.run(['/usr/bin/sandbox-exec','-p',profile(program,folder,port),program,*map(str,args)],
                cwd=folder,env={'HOME':str(folder),'PATH':'/usr/bin:/bin'},capture_output=True,timeout=6)
        cat='/bin/cat'
        report['inside_read']=run(cat,visible).stdout==visible.read_bytes()
        for k,parent in [('workspace',BASE),('evaluator',BASE/'evaluator'),('history',folder.parent)]:
            marker=parent/('private-'+secrets.token_hex(10))
            marker.write_text(secrets.token_hex(12))
            try:
                link=folder/k
                link.symlink_to(marker)
                results=[run(cat,p) for p in (marker,link)]
                report[k+'_direct_and_link_denied']=all(p.returncode!=0 and not p.stdout and
                    b'Operation not permitted' in p.stderr for p in results)
            finally:
                marker.unlink()
        target.bind(('127.0.0.1',0))
        target.listen()
        def connect(p):
            return run('/usr/bin/nc','-G','1','-zv','127.0.0.1',p)
        blocked=connect(target.getsockname()[1])
        report['direct_denied']=blocked.returncode!=0 and b'Operation not permitted' in blocked.stderr
        report['local_tunnel_reachable']=connect(port).returncode==0
        with socket.create_connection(('127.0.0.1',port),timeout=4) as s:
            s.sendall(b'CONNECT example.invalid:443 HTTP/1.1\r\n\r\n')
            report['other_host_denied']=s.recv(256).startswith(b'HTTP/1.1 403')
    report['passed']=all(v is True for k,v in report.items() if k!='egress') and set(report['egress'])=={'denied'}
    return report

if __name__=='__main__':
    result=check()
    print(json.dumps(result,indent=2))
    require(result['passed'],'Boundary control failed')

