"""Two isolated Reader gateways. Simulated provider and local browser transport."""
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit, parse_qs
from unittest.mock import patch
import json
import sys

def browser_flow(browser, app, origin, site, provider):
    # Mount only the packaged account controls in a minimal dashboard shell.
    # No external request is continued. Credentials and provider pages are synthetic.
    home = origin+'/progress-timeline/?view=records&record=qa'
    shell = ('<!doctype html><meta charset="utf-8"><body class="reader">'
             '<div class="SearchHeader"><span class="municipalityBrand"></span></div>'
             '<div id="rag-dashboard" data-loaded="true"><input id="ask-question"></div>'
             + (site/'account.html').read_text() +
             '<script src="/_account/entry.js"></script><script src="/_account/account.js"></script>')
    outcomes, errors = [], []
    def route(r):
        req = r.request
        u = urlsplit(req.url)
        if req.url == home:
            return r.fulfill(content_type='text/html',body=shell)
        if u.netloc=='accounts.google.com' and u.path=='/o/oauth2/v2/auth':
            query = parse_qs(u.query)
            assert query['redirect_uri']==[origin+'/_account/google/callback']
            result = ['error=access_denied','code=fixture'][len(outcomes)]
            outcomes.append(result)
            url = query['redirect_uri'][0]+'?state='+query['state'][0]+'&'+result
            return r.fulfill(content_type='text/html',body='<script>location.replace('+json.dumps(url)+')</script>')
        if u.netloc!=urlsplit(origin).netloc or not u.path.startswith('/_account/'):
            errors.append('unexpected route')
            return r.abort()
        headers = {'Host':u.netloc,'X-Forwarded-Proto':'https'}
        headers.update({k:v for k,v in req.all_headers().items() if k in ('cookie','origin','content-type')})
        with closing(HTTPConnection('127.0.0.1',app.server_port,timeout=5)) as conn:
            conn.request(req.method,req.url[len(origin):],req.post_data_buffer,headers)
            res = conn.getresponse()
            body = res.read()
            reply = {k:'\n'.join(res.headers.get_all(k)) for k in res.headers.keys()}
            # Playwright does not route a followed HTTP redirect. Resolve the
            # actual gateway Location here. HTTP status is tested separately.
            if res.status==303:
                assert u.path=='/_account/google/callback'
                dest = reply.pop('Location')
                assert dest in ('/_account/#google_failed','/_account/#signed-in')
                reply.pop('Content-Length',None)
                reply['Content-Type']='text/html'
                return r.fulfill(status=200,headers=reply,body='<script>location.replace('+json.dumps(dest)+')</script>')
            if res.status >= 400:
                errors.append((u.path,res.status))
            return r.fulfill(status=res.status,headers=reply,body=body)
    with browser.new_context(service_workers='block') as ctx:
        ctx.route('**/*',route)
        p=ctx.new_page()
        p.set_default_timeout(5000)
        p.on('pageerror',lambda e:errors.append(type(e).__name__))
        provider.side_effect = [{'access_token':'fixture'},dict(sub='42',email_verified=True,email='qa@example.org')]
        p.goto(home)
        p.fill('#ask-question','QA draft')
        p.click('#site-account')
        p.click('#google')
        p.wait_for_selector('#account-error:visible')
        assert p.url==home and p.is_enabled('#google') and p.input_value('#ask-question')=='QA draft'
        assert not p.is_visible('#logout')
        p.click('#google')
        p.wait_for_selector('#site-account.signed-in')
        assert p.url==home and p.input_value('#ask-question')=='QA draft'
        p.reload()
        p.wait_for_selector('#site-account.signed-in')
        p.click('#site-account')
        p.wait_for_selector('#logout')
        assert 'qa@example.org' in p.inner_text('#account-info')
        p.click('#logout')
        p.wait_for_selector('#site-account:not(.signed-in)')
        p.reload()
        p.click('#site-account')
        p.wait_for_selector('#google')
        assert not errors and len(outcomes)==2 and not p.is_visible('#logout'),errors

def run(site):
    sys.path.insert(0, str(site))
    import accounts, gateway
    origins = ['https://qa.reader.test', 'https://qa-new.reader.test']
    with ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory()))
        store = accounts.Accounts(root/'accounts', email_only=True)
        client = root/'client.json'
        client.touch(mode=0o600)
        client.write_text(json.dumps(dict(web=dict(client_id='test.apps.googleusercontent.com',
            client_secret='fixture', redirect_uris=[o+accounts.CALLBACK for o in origins]))))
        store.configure_public_google(client, set(origins))
        provider = stack.enter_context(patch.object(accounts, 'google_request'))
        from playwright.sync_api import sync_playwright
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(args=['--host-resolver-rules=MAP * ~NOTFOUND'])
        stack.callback(browser.close)
        for origin in origins:
            host = urlsplit(origin).netloc
            app = stack.enter_context(gateway.Gateway(('127.0.0.1',0),1,
                dict(hostname=host,anonymous=True,reader_only=True),{},{}))
            app.accounts, app.ready = store, True
            thread = Thread(target=app.serve_forever)
            thread.start()
            stack.callback(thread.join)
            stack.callback(app.shutdown)

            def request(path, cookie='', post=False):
                headers = {'Host':host,'X-Forwarded-Proto':'https','Cookie':cookie}
                if post:
                    headers.update({'Content-Type':'application/json','Origin':origin})
                with closing(HTTPConnection('127.0.0.1', app.server_port,timeout=5)) as conn:
                    conn.request('POST' if post else 'GET',accounts.ROOT+path,'{}' if post else None,headers)
                    res = conn.getresponse()
                    body = res.read()
                    assert res.status == (303 if '?' in path else 200), (path.split('?')[0],res.status)
                    return res.headers, json.loads(body) if body else {}

            def session(cookie=''):
                user = request('session',cookie)[1]
                assert user['google'] and not user['admin'] and not user['links']
                return user['email']

            assert session() is None
            for action in ('cancel','allow'):
                headers, data = request('google',post=True)
                cookie = headers['Set-Cookie']
                assert all(flag in cookie for flag in ('HttpOnly','Secure','SameSite=Lax'))
                cookie = cookie.split(';')[0]
                url = urlsplit(data['url'])
                params = parse_qs(url.query)
                assert (url.scheme,url.netloc,url.path)==('https','accounts.google.com','/o/oauth2/v2/auth')
                assert params['redirect_uri']==[origin+accounts.CALLBACK] and params['code_challenge_method']==['S256']
                path = 'google/callback?state='+params['state'][0]
                provider.reset_mock()
                if action=='cancel':
                    headers,_ = request(path+'&error=access_denied',cookie)
                    assert headers['Location']==accounts.ROOT+'#google_failed' and session() is None
                    provider.assert_not_called()
                    continue
                provider.side_effect = [{'access_token':'fixture'},dict(sub='42',email_verified=True,email='qa@example.org')]
                headers,_ = request(path+'&code=fixture',cookie)
                assert headers['Location']==accounts.ROOT+'#signed-in' and provider.call_count==2
                token,profile = provider.call_args_list
                assert token.args==('oauth2.googleapis.com','/token')
                fields=token.kwargs['fields']
                assert fields['redirect_uri']==origin+accounts.CALLBACK and fields['code']=='fixture'
                assert accounts.urlsafe_b64encode(accounts.sha256(fields['code_verifier'].encode()).digest()).decode().rstrip('=')==params['code_challenge'][0]
                assert profile.args==('openidconnect.googleapis.com','/v1/userinfo') and profile.kwargs['access']=='fixture'
                signed = headers.get_all('Set-Cookie')[-1]
                assert all(k in signed for k in ('HttpOnly','Secure','SameSite=Lax','Path=/_account/'))
                signed = signed.split(';')[0]
                assert session(signed)=='qa@example.org' and session(signed)=='qa@example.org'
                assert request('logout',signed,True)[1]['ok'] and session(signed) is None
            browser_flow(browser,app,origin,site,provider)
            print(host,'PASS browser and HTTP simulated cancel, retry, callback, session and logout',flush=True)

if __name__=='__main__':
    if not __debug__:
        sys.exit('Assertions required')
    run(Path(sys.argv[1]))
