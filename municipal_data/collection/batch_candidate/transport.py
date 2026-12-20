"""Only explicit online commands instantiate this transport. No SDK retry defaults."""
from http.client import HTTPSConnection, HTTPException
from urllib.parse import quote
import json
import os
import secrets
import re
import ledger as L


class RemoteError(Exception):
    def __init__(self,status,code,request_id=None):
        self.request_id=request_id
        self.status=status
        self.code=code
        super().__init__(f'OpenAI HTTP {status} ({code})')


def ident(value):
    L.require(isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_-]{2,160}',value),'Invalid API identifier')
    return value


class API:
    def __init__(self,key=None):
        if key is None:
            key=os.environ.get('OPENAI_API_KEY')
        if not key and os.environ.get('DESK_KEY_REF'):
            import mac_key
            key=mac_key.lookup(os.environ['DESK_KEY_REF'])
        L.require(key and key.startswith('sk-') and key.isascii() and not re.search(r'\s',key),
                  'Use OPENAI_API_KEY or an authorized DESK_KEY_REF')
        self._key=key

    def call(self,method,path,data=None,mime='application/json',raw=False,*,client_id=None,with_id=False):
        conn=HTTPSConnection('api.openai.com',timeout=150)
        try:
            if isinstance(data,dict):
                data=L.encode(data).encode()
            headers={'Authorization':'Bearer '+self._key,'Content-Type':mime}
            if client_id:
                headers['X-Client-Request-Id']=ident(client_id)
            conn.request(method,'/v1/'+path,data,headers)
            response=conn.getresponse()
            request_id=response.getheader('x-request-id')
            payload=response.read()
            if response.status//100!=2:
                try:
                    code=str(json.loads(payload)['error']['code'])
                except (ValueError,KeyError,TypeError):
                    code='request error'
                raise RemoteError(response.status,re.sub('[^a-zA-Z0-9_-]','',code)[:64],request_id)
            if with_id:
                return json.loads(payload),request_id
            return payload if raw else json.loads(payload)
        except HTTPException as ex:
            # Interrupted reads and lost acknowledgements must take the same
            # reconciliation path as a network timeout.
            raise OSError(type(ex).__name__) from ex
        finally:
            conn.close()

    def create_response(self,job,rid,body,mode):
        L.require(mode in ('8h','standard'),'Unknown Responses mode')
        data=dict(body,service_tier='default',background=mode=='8h',
                  metadata=dict(desk_candidate=ident(job),request=ident(rid)))
        if mode=='8h':
            data['background_options']={'completion_window':'8h'}
        return self.call('POST','responses',data,client_id=job,with_id=True)

    def retrieve_response(self,remote):
        return self.call('GET','responses/'+ident(remote),with_id=True)

    def count(self,body):
        # This endpoint counts the exact multimodal input, without running inference.
        data={k:body[k] for k in ('model','instructions','input','text','reasoning')}
        return self.call('POST','responses/input_tokens',data)['input_tokens']

    def upload(self,name,content):
        b=secrets.token_hex(16)
        form=(f'--{b}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nbatch\r\n'
              f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{ident(name)}.jsonl"\r\n'
              'Content-Type: application/jsonl\r\n\r\n').encode()+content+f'\r\n--{b}--\r\n'.encode()
        return ident(self.call('POST','files',form,'multipart/form-data; boundary='+b)['id'])

    def submit(self,name,file):
        return self.call('POST','batches',dict(input_file_id=ident(file),endpoint='/v1/responses',
            completion_window='24h',metadata={'desk_candidate':name}))

    def lookup(self,remote):
        return self.call('GET','batches/'+ident(remote))

    def cancel(self,remote):
        return self.call('POST','batches/'+ident(remote)+'/cancel',{})

    def recover(self,name,file):
        # Reconcile a lost acknowledgement, never repeat a possibly accepted POST.
        endpoint='batches' if file else 'files'
        url=endpoint+'?limit=100'+('' if file else '&purpose=batch')
        matches=[]
        cursor=''
        for _ in range(10):
            page=self.call('GET',url+cursor)
            for row in page['data']:
                if file:
                    if ((row.get('metadata') or {}).get('desk_candidate')==name
                            and row['input_file_id']==file):
                        matches.append(row)
                elif row.get('filename')==name+'.jsonl':
                    matches.append(row)
            if not page.get('has_more'):
                break
            cursor='&after='+quote(ident(page['data'][-1]['id']))
        else:
            raise ValueError("Incomplete reconciliation. No resubmission.")
        L.require(len(matches)==1,'Unknown upload/submission. Inspect remote records. No resubmission.')
        return ident(matches[0]['id'])

    def download(self,file):
        return self.call('GET','files/'+ident(file)+'/content',raw=True)

    def delete(self,file):
        try:
            row=self.call('DELETE','files/'+ident(file))
            L.require(row['id']==file and row['deleted'] is True,'File deletion unconfirmed')
        except RemoteError as e:
            if e.status!=404:
                raise
