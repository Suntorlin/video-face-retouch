"""Local web page for the tool: ./retouch-ui. Python standard library only.

The server listens on 127.0.0.1 only. It keeps the videos and images in a private temporary folder and removes the folder when it stops."""
import argparse,fcntl,glob,hmac,json,math,os,re,secrets,shutil,signal,socket,subprocess,sys,tempfile,threading,time,traceback,webbrowser
from http.cookies import SimpleCookie,CookieError
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,quote,unquote,urlsplit
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path[0]=os.path.dirname(HERE)
try: import cv2,core,image,video
except ImportError as e: raise SystemExit(f'A package is missing: {e}\nInstall the packages: .venv/bin/pip install -r requirements.txt')

PORT=8420
PREFIX='video-face-retouch-ui-'
STATIC={'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),'/text.js':('text.js','text/javascript'),'/style.css':('style.css','text/css')}
FILES={'input':'input','output':'run/out.mp4','compare':'run/out-compare.jpg','frames':'run/out-frames.jpg','log':'run/out.json','before':'preview/before.png',**{lv:f'preview/{lv}.png' for lv in core.LEVELS}}
TYPES={'.mp4':'video/mp4','.m4v':'video/mp4','.mov':'video/quicktime','.webm':'video/webm','.mkv':'video/x-matroska','.jpg':'image/jpeg','.png':'image/png','.json':'application/json'}
CONTAINERS={'mov','mp4','matroska','webm','avi','mpegts','mpeg','flv','asf','ogg','mxf'}     # no playlists and no images: a playlist can open other files
SPARE=200<<20                                       # free disk space that must stay

class Refused(Exception):
    def __init__(s,status,code): s.status,s.code=status,code

class Job:
    """One child process. It has its own process group, so that no ffmpeg or worker process stays."""
    def __init__(s,kind,spec,folder):
        s.kind,s.state,s.error,s.result,s.stage,s.done,s.total,s.t0,s.t1=kind,'running',None,None,'analyze',0,0,time.monotonic(),None; s.folder=folder; s.saved=False; s.still=spec['image']; s.part=None; s.settings={k:spec[k] for k in('skip','level','at','options','force','denoise') if k in spec}
        shutil.rmtree(folder,ignore_errors=True); os.mkdir(folder)
        s.p=subprocess.Popen([sys.executable,os.path.join(HERE,'job.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,start_new_session=True)
        s.p.stdin.write((json.dumps(dict(spec,kind=kind,dir=folder))+'\n').encode()); s.p.stdin.flush()
        s.reader=threading.Thread(target=s.read,daemon=True); s.reader.start()
    def read(s):
        for line in s.p.stdout:
            m=json.loads(line)
            if 'stage' in m: s.stage,s.done,s.total=m['stage'],m['done'],m['total']
            elif 'part' in m: s.part=m['part']           # the levels of an image that are ready
            else: s.error,s.result=s.error or m.get('error'),m.get('result')
        s.p.wait()
        try:                                         # normally nothing is left. SIGTERM first, so that Python can delete its semaphores
            os.killpg(s.p.pid,signal.SIGTERM)
            for _ in range(40): time.sleep(.05); os.killpg(s.p.pid,0)
            os.killpg(s.p.pid,signal.SIGKILL)
        except (ProcessLookupError,PermissionError): pass
        if s.error or s.result is None:
            s.error=s.error or 'internal'; shutil.rmtree(s.folder,ignore_errors=True)
        s.t1=time.monotonic(); s.state='cancelled' if s.error=='cancelled' else 'failed' if s.error else 'done'
    def stop(s):
        if s.still and s.state=='running':           # an image job has no files or processes outside its folder and group, so end it at once
            s.error='cancelled'
            try: os.killpg(s.p.pid,signal.SIGTERM)
            except (ProcessLookupError,PermissionError): pass
        try: s.p.stdin.close()
        except OSError: pass
        s.reader.join(12)
    def view(s): return dict(state=s.state,settings=s.settings,error=s.error,result=s.result,part=s.part if s.state=='running' else None,stage=s.stage,done=s.done,total=s.total,saved=s.saved,elapsed=round((s.t1 or time.monotonic())-s.t0,1))

class App:
    def __init__(s):
        for old in glob.glob(os.path.join(tempfile.gettempdir(),PREFIX+'*')): s.sweep(old)
        s.root=tempfile.mkdtemp(prefix=PREFIX); s.lockfile=open(os.path.join(s.root,'lock'),'w'); fcntl.flock(s.lockfile,fcntl.LOCK_EX)
        s.key=secrets.token_urlsafe(24); s.items={}; s.job=None; s.lock=threading.RLock(); s.closed=False
    @staticmethod
    def sweep(old):                                 # a folder without a lock belongs to a server that did not stop correctly
        try:
            if os.path.islink(old) or os.stat(old).st_uid!=os.getuid(): return
            with open(os.path.join(old,'lock')) as f: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB); shutil.rmtree(old,ignore_errors=True)
        except OSError: pass
    def close(s):
        s.closed=True
        if s.job: s.job.stop()
        shutil.rmtree(s.root,ignore_errors=True)
    @staticmethod
    def paths(v):                                   # {name in the address: file in the folder of the item}
        if v['format']: return {'input':'input','before':'before.png',**{lv:'run/'+lv+image.EXT[v['format']][0] for lv in core.IMAGE_LEVELS},**{lv+'_part':'preview/'+lv+image.EXT[v['format']][0] for lv in core.ADJUSTABLE}}      # _part: with the last options that the user set
        return FILES
    def room(s): return max(0,(shutil.disk_usage(s.root).free-SPARE)//2)     # the output needs space too
    def item(s,id):
        if id not in s.items: raise Refused(404,'gone')
        return s.items[id]
    def add(s,name,size,body):
        bad=core.check_setup()
        if bad: raise Refused(409,bad[0])
        if size<=0: raise Refused(400,'not_video')
        if size>s.room(): raise Refused(413,'disk_full')
        name=re.sub(r'[\x00-\x1f\x7f‪-‮⁦-⁩]','',re.split(r'[/\\]',name)[-1])[:120].strip('. ') or 'video.mp4'
        ext=os.path.splitext(name)[1].lower(); id=secrets.token_hex(16); d=os.path.join(s.root,id); os.mkdir(d); path=os.path.join(d,'input')
        try:
            with open(path,'wb') as f:
                while size:
                    b=body.read(min(size,1<<20))
                    if not b: raise ConnectionError
                    f.write(b); size-=len(b)
            if image.kind(path):
                try: pic=image.read(path)
                except video.Stop as e: raise Refused(415,e.kind)
                image.write(os.path.join(d,'before.png'),image.encode(pic,pic['im'],'PNG',1))       # the page shows this copy. Browsers do not agree on the EXIF orientation of a PNG
                if s.closed: raise Refused(503,'gone')
                s.items[id]=dict(id=id,name=name,format=pic['format'],type='image/'+pic['format'].lower(),dir=d,path=path,info=dict(w=pic['w'],h=pic['h'],c2pa=bool(pic['c2pa']),more=pic['more']),preview=None,run=None)
                return s.view(id)
            head=subprocess.run([video.FF,'-hide_banner','-protocol_whitelist','file','-i',path],stdin=subprocess.DEVNULL,capture_output=True,text=True,errors='replace').stderr
            kind=re.search(r'^Input #0, (\S+), from',head,re.M)
            if not kind or not CONTAINERS&set(kind[1].split(',')): raise Refused(415,'not_video')
            try: info=video.probe(path)
            except video.Stop as e: raise Refused(415,e.kind)
            if s.closed: raise Refused(503,'gone')
            s.items[id]=dict(id=id,name=name,format=None,type=TYPES.get(ext,'video/mp4'),dir=d,path=path,info=info,preview=None,run=None)
        except OSError as e:
            shutil.rmtree(d,ignore_errors=True)
            if e.errno==28: raise Refused(413,'disk_full')
            raise
        except BaseException: shutil.rmtree(d,ignore_errors=True); raise
        return s.view(id)
    def view(s,id):
        v=s.item(id); i=v['info']
        if v['format']: return dict(id=id,kind='image',name=v['name'],format=v['format'],width=i['w'],height=i['h'],c2pa=i['c2pa'],more=i['more'],levels=list(core.IMAGE_LEVELS),default=core.IMAGE_DEFAULT,adjustable=list(core.ADJUSTABLE),preview=v['preview'] and v['preview'].view(),run=v['run'] and v['run'].view())
        return dict(id=id,kind='video',name=v['name'],width=i['w'],height=i['h'],levels=list(core.LEVELS),default=core.DEFAULT,adjustable=[],fps=i['fps'],duration=round(i['n']/i['fps'],3),c2pa=i['c2pa'],vfr=i['vfr'],preview=v['preview'] and v['preview'].view(),run=v['run'] and v['run'].view())
    def start(s,id,kind,q):
        length=1e9; still=bool(s.item(id)['format'])
        try:
            skip=[[float(a),float(b)] for a,b in q.get('skip',[])]
            if len(skip)>200 or not all(0<=a<b<length for a,b in skip): raise ValueError       # also refuses NaN
            spec=dict(skip=skip,image=still)
            if still:
                if kind=='preview': spec['options']=core.clean_options(**q['options']); spec['denoise']=q.get('denoise') is not False
                spec['force']=q.get('force') is True
            elif kind=='preview':
                spec['at']=float(q['at'])
                if not 0<=spec['at']<length: raise ValueError
            else:
                spec['level']=q.get('level',core.DEFAULT)
                if spec['level'] not in core.LEVELS: raise ValueError
        except (TypeError,ValueError,KeyError,AttributeError): raise Refused(400,'bad_request')
        bad=core.check_setup()
        if bad: raise Refused(409,bad[0])
        with s.lock:
            v=s.item(id)
            if still and kind=='preview' and s.job is v['preview'] and s.job: s.job.stop()            # the user moved the slider again
            if s.closed or s.job and s.job.state=='running': raise Refused(409,'busy')
            if still and kind=='run': v['preview']=None                 # it belongs to the last run
            if still and kind=='preview': spec['force']=bool(v['run'] and v['run'].settings['force'])
            s.job=v[kind]=Job(kind,dict(spec,src=v['path']),os.path.join(v['dir'],kind))
        return s.view(id)
    def cancel(s,id):
        v=s.item(id); j=s.job
        if j and j in(v['preview'],v['run']): j.stop()
        return s.view(id)
    def remove(s,id):
        with s.lock: v=s.items.pop(id,None); j=s.job
        if v:
            if j and j in(v['preview'],v['run']): j.stop()
            shutil.rmtree(v['dir'],ignore_errors=True)
        return {}

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'; timeout=60; server_version='retouch-ui'; sys_version=''
    app=None; hosts=()
    def log_message(s,*a): pass
    def head(s,status,type,length,extra=()):
        s.send_response(status); s.send_header('Content-Type',type+('; charset=utf-8' if type.startswith('text/') else '')); s.send_header('Content-Length',str(length))
        for k,v in(('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),('Cross-Origin-Resource-Policy','same-origin'),
                   ('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),*extra): s.send_header(k,v)
        if s.close_connection: s.send_header('Connection','close')
        s.end_headers()
    def reply(s,body,status=200,type='application/json',extra=()):
        b=body if isinstance(body,bytes) else (body if type!='application/json' else json.dumps(body)).encode(); s.head(status,type,len(b),extra)
        if s.command!='HEAD': s.wfile.write(b)
    def handle_one_request(s):
        try: super().handle_one_request()
        except (ConnectionError,TimeoutError): s.close_connection=True          # the browser closed the connection
    def allowed(s,path,query):
        cookie=f'retouch_ui_{s.server.server_port}'; key=s.app.key
        if s.headers.get('Host') not in s.hosts: raise Refused(403,'forbidden')                              # another site name that points to this computer
        if s.command not in('GET','HEAD') and s.headers.get('Origin') not in['http://'+h for h in s.hosts]: raise Refused(403,'forbidden')     # a request from another site
        if path!='/' and s.headers.get('Sec-Fetch-Site','same-origin') not in('same-origin','none'): raise Refused(403,'forbidden')
        try: sent=SimpleCookie(s.headers.get('Cookie','')).get(cookie)
        except CookieError: sent=None
        same=lambda v:hmac.compare_digest(v.encode(),key.encode())
        if path=='/' and same(query.get('key',[''])[0]): return [('Set-Cookie',f'{cookie}={key}; Path=/; HttpOnly; SameSite=Strict')]
        if not sent or not same(sent.value): raise Refused(403,'forbidden')                                  # another user of this computer
        return []
    def route(s):
        u=urlsplit(s.path); path=u.path; query=parse_qs(u.query,keep_blank_values=True); post=s.command=='POST'
        if s.command not in('GET','HEAD'): s.close_connection=True                 # do not read the rest of a refused upload as a new request
        cookies=s.allowed(path,query)
        if s.command in('GET','HEAD'):
            if path in STATIC:
                name,type=STATIC[path]
                with open(os.path.join(HERE,'static',name),'rb') as f: return s.reply(f.read(),type=type,extra=cookies)
            if path=='/api/check': return s.reply(dict(problems=core.check_setup(),room=s.app.room()))
        if post and path=='/api/videos': return s.reply(s.app.add(unquote(s.headers.get('X-Name','')),s.length(),s.rfile),201)
        m=re.fullmatch(r'/api/videos/([0-9a-f]{32})(?:/(\w+)(?:/(\w+))?)?',path)
        if not m: raise Refused(404,'not_found')
        id,verb,name=m.groups()
        if post and verb in('preview','run') and not name:
            n=s.length()
            if n>1<<16: raise Refused(413,'bad_request')
            try: q=json.loads(s.rfile.read(n) or b'{}')
            except ValueError: raise Refused(400,'bad_request')
            return s.reply(s.app.start(id,verb,q),202)
        if post and verb=='cancel' and not name: return s.reply(s.app.cancel(id))
        if s.command=='DELETE' and not verb: return s.reply(s.app.remove(id))
        if s.command in('GET','HEAD'):
            if not verb: return s.reply(s.app.view(id))
            if verb=='frame' and not name: return s.still(id,query)
            if verb=='file' and name in s.app.paths(s.app.item(id)): return s.file(id,name,'save' in query)
        raise Refused(404,'not_found')
    def length(s):
        try: n=int(s.headers['Content-Length'])
        except (TypeError,ValueError): raise Refused(411,'bad_request')
        if n<0: raise Refused(400,'bad_request')
        return n
    def still(s,id,query):
        v=s.app.item(id)
        if v['format']: raise Refused(404,'not_found')
        out=query.get('of')==['output']; path=os.path.join(v['dir'],FILES['output']) if out else v['path']
        try: at=float(query['at'][0]); assert math.isfinite(at) and 0<=at<1e9
        except (KeyError,ValueError,AssertionError): raise Refused(400,'bad_request')
        try: im=core.frame(path,video.probe(path) if out else v['info'],at)
        except video.Stop: im=None
        if im is None: raise Refused(404,'not_found')
        s.reply(cv2.imencode('.jpg',im,[cv2.IMWRITE_JPEG_QUALITY,92])[1].tobytes(),type='image/jpeg')
    def file(s,id,name,save):
        v=s.app.item(id); path=os.path.join(v['dir'],s.app.paths(v)[name]); type=v['type'] if name=='input' else TYPES[os.path.splitext(path)[1]]; extra=[('Accept-Ranges','bytes')]
        end={'output':'-retouch.mp4','compare':'-retouch-compare.jpg','frames':'-retouch-frames.jpg','log':'-retouch.json'}.get(name)
        if v['format'] and name in core.IMAGE_LEVELS: end=f'-retouch-{name}'+os.path.splitext(path)[1]
        if name.endswith('_part') and v['preview']: end=f"-retouch-{name[:-5]}-{v['preview'].settings['options']['strength']*100:.0f}"+('' if v['preview'].settings['denoise'] else '-grain')+os.path.splitext(path)[1]
        if save and end: extra.append(('Content-Disposition',"attachment; filename*=UTF-8''"+quote(os.path.splitext(v['name'])[0]+end,safe='')))
        try:
            if name=='log':                          # the log has the names of the temporary files. Show the names that the user knows
                with open(path) as f: log=dict(json.load(f),input=v['name'],output=os.path.splitext(v['name'])[0]+'-retouch.mp4')
                return s.reply(json.dumps(log,ensure_ascii=False,indent=1).encode(),extra=extra[1:])
            f=open(path,'rb')
        except FileNotFoundError: raise Refused(404,'not_found')
        with f:
            size=os.fstat(f.fileno()).st_size; a,b,status=0,size-1,200
            r=re.fullmatch(r'bytes=(\d*)-(\d*)',s.headers.get('Range',''))
            if r and(r[1] or r[2]):
                a,b=(int(r[1]),min(int(r[2] or size-1),size-1)) if r[1] else (max(0,size-int(r[2])),size-1)
                if a>b: s.head(416,'text/plain',0,[('Content-Range',f'bytes */{size}')]); return
                status=206; extra.append(('Content-Range',f'bytes {a}-{b}/{size}'))
            s.head(status,type,b-a+1,extra)
            if s.command=='HEAD': return
            f.seek(a); n=b-a+1
            while n and(c:=f.read(min(n,1<<20))): s.wfile.write(c); n-=len(c)
            if save and name=='output' and not n and b==size-1 and v['run']: v['run'].saved=True       # the browser has the full file. The page can delete the result without a question
    def go(s):
        try: s.route()
        except Refused as e:
            if s.path.startswith('/api/'): s.reply(dict(error=e.code),e.status)
            else: s.reply('Open the link that ./retouch-ui shows in the terminal.\n' if e.code=='forbidden' else 'Not found.\n',e.status,'text/plain')
        except (ConnectionError,TimeoutError): raise
        except Exception: traceback.print_exc(); s.close_connection=True; s.reply(dict(error='internal'),500)
    do_GET=do_HEAD=do_POST=do_DELETE=go

class Server(ThreadingHTTPServer):
    daemon_threads=True
    def server_bind(s):                              # the standard version asks DNS for the host name
        s.socket.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.socket.bind(s.server_address); s.server_address=s.socket.getsockname(); s.server_name,s.server_port=s.server_address[:2]

def main():
    ap=argparse.ArgumentParser(prog='retouch-ui',description='Open the local web page of the tool. The page works on this computer only.'); ap.add_argument('--port',type=int,help=f'port (default: {PORT}, or a free port if it is in use)'); ap.add_argument('--no-browser',action='store_true',help='do not open the browser')
    a=ap.parse_args()
    try: srv=Server(('127.0.0.1',PORT if a.port is None else a.port),Handler)
    except (OSError,OverflowError) as e:
        if a.port is not None: raise SystemExit(f'Port {a.port} cannot be used: {e}')
        srv=Server(('127.0.0.1',0),Handler)
    def quit(*_): raise KeyboardInterrupt
    for x in(signal.SIGTERM,signal.SIGHUP): signal.signal(x,quit)
    app=App()
    try:
        Handler.app=app; Handler.hosts=(f'127.0.0.1:{srv.server_port}',f'localhost:{srv.server_port}'); url=f'http://127.0.0.1:{srv.server_port}/?key={app.key}'
        print(f'Open this link: {url}\nTo stop, press Ctrl+C. The tool then deletes the files and results that are not downloaded.',flush=True)
        if not a.no_browser and(sys.platform=='darwin' or os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')): threading.Thread(target=webbrowser.open,args=(url,),daemon=True).start()
        srv.serve_forever()
    except KeyboardInterrupt: print('\nStopping')
    finally:
        for x in(signal.SIGINT,signal.SIGTERM,signal.SIGHUP): signal.signal(x,signal.SIG_IGN)
        app.close()

if __name__=='__main__': main()
