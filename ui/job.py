"""Run one preview or one full retouch in its own process. server.py starts this file.

The first line of stdin is the task (JSON). Each line of stdout is one message (JSON): progress, result or error.
When the server closes stdin, or when the server dies, the job stops and removes its unfinished files."""
import json,os,signal,sys,threading,time,traceback
sys.path[0]=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import cv2
import core,image

def main():
    # Keep the two pipes for this file only. ffmpeg and the worker processes must not read or write them
    task=os.fdopen(os.dup(0),'rb'); out=os.fdopen(os.dup(1),'w',encoding='utf-8')
    null=os.open(os.devnull,os.O_RDONLY); os.dup2(null,0); os.close(null); os.dup2(2,1)
    spec=json.loads(task.readline()); stop=threading.Event(); last=[None,0.]
    def send(**m):
        try: out.write(json.dumps(m)+'\n'); out.flush()
        except BrokenPipeError: pass                    # the server died. watch() stops the job
    def watch():
        task.read(); stop.set(); time.sleep(8)
        if os.getpgrp()==os.getpid(): os.killpg(0,signal.SIGKILL)       # the job did not stop in time. Stop only its own process group
        os._exit(1)
    threading.Thread(target=watch,daemon=True).start()
    def progress(stage,done,total):
        now=time.monotonic()
        if stage!=last[0] or done>=total or now-last[1]>.2: last[:]=stage,now; send(stage=stage,done=done,total=total)
    try:
        opt=dict(skip=[tuple(s) for s in spec['skip']],progress=progress,cancel=stop.is_set); d=spec['dir']
        if spec['kind']=='preview' and not spec['image']:
            r=core.preview(spec['src'],spec['at'],**opt)
            for name,im in dict(before=r.pop('before'),**r['after']).items(): cv2.imwrite(os.path.join(d,name+'.png'),im,[cv2.IMWRITE_PNG_COMPRESSION,1])
            r['after']=list(r['after'])
        elif spec['image']:                # run: all levels at once, so that the page can switch between them. preview: the adjustable levels with other options
            pic=image.read(spec['src']); opt.pop('skip'); ready=[]
            def each(lv,im,log):           # the page shows a level as soon as its file is ready. The default level is the first one
                if stop.is_set(): raise core.Cancelled
                image.write(os.path.join(d,lv+image.EXT[pic['format']][0]),image.encode(pic,im)); ready.append(lv); send(part=dict(log,after=ready))
            _,r=core.retouch_image(pic,each=each,**(dict(levels=core.ADJUSTABLE,options=spec['options'],denoise=spec['denoise']) if spec['kind']=='preview' else {}),force=spec['force'],**opt); r['after']=ready
        else: r=core.process(spec['src'],os.path.join(d,'out.mp4'),spec['level'],**opt)
        send(result=r)
    except core.Cancelled: send(error='cancelled')
    except core.Stop as e: print(e,file=sys.stderr); send(error=e.kind)
    except Exception as e: traceback.print_exc(); send(error='disk_full' if isinstance(e,OSError) and e.errno==28 else 'internal')

if __name__=='__main__': main()
