"""Core of the tool. The command line (retouch.py) and the web page (ui/) both call this file.

process()        retouch a full video, return the log
preview()        retouch one frame of a video, return images
frame()          read one frame of a video
process_image()  retouch an image file, return the log
retouch_image()  retouch an image at one or more levels, return images
check_setup()    find missing ffmpeg or model files
"""
import itertools,json,os,shutil,subprocess,threading,time,multiprocessing as mp
import cv2,numpy as np
import video,image,analyze,track,fix,clean
from scipy.spatial import Delaunay
from video import Stop

LEVELS=tuple(fix.LEVEL)
DEFAULT='medium'
IMAGE_DEFAULT='clean'
JOBS=max(2,(os.cpu_count() or 4)*3//4)

# The options of the level clean, with their default values. They go through the whole tool as one dict, and end as arguments of clean.clean().
# To add an option, add it here, check it in clean_options(), and give it a command-line option in retouch.py
CLEAN=dict(strength=1.)
def clean_options(**given):
    """Return all options of the level clean. A wrong name or value raises ValueError."""
    if set(given)-set(CLEAN): raise ValueError('unknown option')
    o={**CLEAN,**given}; o['strength']=float(o['strength'])
    if not 0<=o['strength']<=1: raise ValueError('strength must be a number from 0 to 1')
    return o
def _by_level(lv): return lambda im,todo,options:_fix((im,todo,lv))
def _clean(im,todo,options):
    for g,_ in todo: im=clean.clean(im,g,**options)
    return im
# The levels for images: {name: function(im, todo, options)}. todo is [(face, moles)], see image_moles(). The function returns a new image and does not change im.
# To add a level that is only for images, add one line here and its texts (name and name_text) in ui/static/text.js. The command line and the page read this list
IMAGE_LEVELS={'clean':_clean,**{lv:_by_level(lv) for lv in LEVELS}}
ADJUSTABLE=('clean',)                  # the levels that use the options

class Cancelled(Exception): pass

def check_setup():
    """Return the problems that stop the tool: no_ffmpeg, old_ffmpeg, no_x264, models_missing."""
    bad=[]; video.FF=video.FF or shutil.which('ffmpeg')
    try:                               # encode one gray frame with the options that the tool needs
        r=subprocess.run([video.FF or '','-v','error','-f','rawvideo','-pix_fmt','gray','-s','64x64','-i','-','-fps_mode','cfr','-c:v','libx264','-f','null','-'],input=b'\x80'*4096,capture_output=True)
        if r.returncode: bad.append('old_ffmpeg' if b'fps_mode' in r.stderr else 'no_x264')
    except OSError: bad.append('no_ffmpeg')
    if analyze.missing(): bad.append('models_missing')
    return bad

def process(src,dst,level=DEFAULT,skip=(),crf=16,jobs=JOBS,qa=True,progress=None,cancel=None):
    """Retouch src and write dst (.mp4), its .json log and the comparison images. Return the log.

    skip: [(start,end)] in seconds. progress(stage,done,total): stage is analyze, retouch or check.
    cancel(): return True to stop. Then process() removes its files and raises Cancelled.
    If no face can be retouched, the log has output=None and no file is made. A problem that the user can solve raises video.Stop."""
    if not dst.endswith('.mp4'): raise ValueError('dst must end with .mp4')
    if os.path.exists(dst): raise FileExistsError(dst)
    analyze.check(); t0=time.time(); info=video.probe(src); base=dst[:-4]
    S,C,note,n=analyse(lambda:video.frames(src,info),info,jobs,skip,_ticker('analyze',info['n'],progress,cancel)); t1=time.time()
    todo=_todo(S); short=[n,info['n']] if video.damaged(src,info,n) else None; warnings=[]
    if short: warnings.append(f"The tool read only {n} of about {info['n']} frames, so the output is shorter than the input. The input file is possibly damaged or incomplete")
    if not todo: return dict(input=os.path.basename(src),output=None,level=level,frames=n,fps=info['fps'],retouched=0,skipped=spans(note,info['fps']),warnings=warnings,short=short)
    tick=_ticker('retouch',n,progress,cancel); tick(0); ctx=mp.get_context('spawn'); wr=video.Writer(src,dst,info,crf)
    try:
        with ctx.Pool(jobs,_init) as P:
            for k,im in enumerate(imap(P,_fix,((im,todo.get(i,[]),level) for i,im in enumerate(video.frames(src,info))),jobs*3,tick)): wr.write(im); tick(k+1)
        wr.close()
    except BaseException: wr.abort(); raise
    t2=time.time(); full=sum(1 for i in todo if max(g['k'] for g,_ in todo[i])>=.999)
    rep=dict(input=os.path.basename(src),output=os.path.basename(dst),level=level,frames=n,fps=info['fps'],retouched=len(todo),full_strength=full,cuts=[round(c/info['fps'],2) for c in sorted(C)],segments=[dict(start=round(s['a']/info['fps'],2),end=round((s['b']+1)/info['fps'],2),moles=len(s['moles'])) for s in S],skipped=spans(note,info['fps']),seconds=dict(analyse=round(t1-t0,1),retouch=round(t2-t1,1)),warnings=warnings)
    if info['c2pa']: rep['warnings'].append('The input has C2PA content credentials. Re-encoding makes them invalid. If the video is AI-generated, label it by hand when you publish it')
    if info['vfr']: rep['warnings'].append('The input has a variable frame rate. The output has a constant frame rate')
    if qa:
        import qa as check
        try: rep['qa']=check.run(src,dst,info,S,C,base,_ticker('check',n,progress,cancel))
        except Cancelled: os.unlink(dst); raise
        rep['seconds']['qa']=round(time.time()-t2,1)
    with open(base+'.json','w') as f: json.dump(rep,f,ensure_ascii=False,indent=1)
    rep['short']=short; rep['faces']=[[round(i/info['fps'],3),*_box(todo[i],info)] for i in sorted(todo) if i%max(1,round(info['fps']/5))==0]      # short and faces are not in the .json file. Only the web page uses them
    return rep

def preview(src,at,levels=LEVELS,skip=(),jobs=JOBS,progress=None,cancel=None):
    """Retouch the frame at the time `at` (seconds). Return its time, before (image), after ({level: image}), strength (0-1), why and face.

    The tool needs the frames around a frame to find moles and to set the strength. The preview reads only 1 second before and after it, so it can differ a little from process()."""
    analyze.check(); info=video.probe(src); fps=info['fps']; w=round(fps); k=_index(info,at); a=max(0,k-w); hit=[None,None]
    def source():
        for i,im in enumerate(itertools.islice(video.frames(src,info,a),k-a+w+1)):
            if i<=k-a: hit[:]=i,im
            yield im
    S,_,note,_=analyse(source,info,jobs,[(s-a/fps,e-a/fps) for s,e in skip],_ticker('analyze',k-a+w+1,progress,cancel))
    i,im=hit; todo=_todo(S).get(i,[])
    return dict(at=(a+i)/fps,before=im,after={lv:_fix((im,todo,lv)) for lv in levels} if todo else {},strength=max((g['k'] for g,_ in todo),default=0.),why=note.get(i,''),face=_box(todo,info) if todo else None)

def image_moles(im,face):
    """Find the moles of one face in a single image. face['p'] has the landmarks in pixels.

    Return [(landmark numbers, weights, radius, depth)], the same as track.moles(). The position of a mole is (face['p'][numbers]*weights[:,None]).sum(0), and the radius is relative to the eye distance.
    The search for videos needs many frames: in a single image it takes pores and beard stubble for moles. So this function uses clean.find_moles()."""
    p=face['p'][:468].astype(np.float64); u=float(np.linalg.norm(np.subtract(*track.EYE(face['p'])))); t=Delaunay(p); O=[]
    for x,y,r,c in clean.find_moles(im,face):
        i=int(t.find_simplex([x,y]))
        if i>=0: T=t.transform[i]; b=T[:2]@([x,y]-T[2]); O.append((t.simplices[i],np.r_[b,1-b.sum()],r/u,c))
    return O

def _faces(im,force):                  # analyze one image. Return (all faces, [(face, None)] of the faces to retouch, number of cartoon and CG faces, reason)
    h,w=im.shape[:2]; F=[]; S=[]; note={}; cg=0
    if min(w,h)*min(1,960/max(w,h))>=16:                          # the face detection cannot use a smaller image
        if not analyze._S: analyze.init()
        try: _,th,F=analyze.one((0,im))
        finally: cv2.setNumThreads(-1)
        R=[(i,th,F) for i in range(8)]; S,_,note=track.segments(R,24,w,h,cg=not force); cg=len(track.segments(R,24,w,h,cg=False)[0])-len(S)       # a short video of the same frame, so that the rules for the strength are the same
    todo=[(s['f'][0],None) for s in S if 0 in s['f']]
    return F,todo,cg,note.get(0) or next((f['why'] for f in F if f['why']),'' if todo else 'no face found')

def retouch_image(pic,levels=tuple(IMAGE_LEVELS),options=None,force=False,denoise=True,moles=image_moles,progress=None,cancel=None,each=None):
    """Retouch all faces of pic, which comes from image.read(). Return ({level: image}, log). If no face can be retouched, there are no images.

    options: see CLEAN. force: also retouch faces that look like a cartoon or CG face. The log has their number in cg.
    denoise: if the image has grain or JPEG blocks, remove them from the full image before the level clean. The other levels always use the original image. The log has the measured values in grain.
    each(level,image,log): the function gives each image to it as soon as it is ready, and returns no images. skipped in the log has the levels without a face to retouch.
    moles(im,face): see image_moles(). progress and cancel: see process()."""
    analyze.check(); options=clean_options(**(options or {})); im=pic['im']; tick=_ticker('analyze',1,progress,cancel); tick(0); out={}; warnings=[]; A={}
    if pic['c2pa']: warnings.append('The input has C2PA content credentials. Saving the image again makes them invalid. They can contain a small copy of the original image. If the image is AI-generated, label it by hand when you publish it')
    if pic['more']: warnings.append('The input has more than one image, for example an HDR gain map. The output has the main image only')
    rep=dict(ai=pic['ai'],aigc=any(pic['aigc'].values()),grain=None,skipped={},warnings=warnings); base=im
    if 'clean' in levels and min(im.shape[:2])>=64: base,rep['grain']=clean.prepare(im,denoise)
    def faces(src):                    # the grain can hide a face, so analyze the image that the level uses. Only once if both are the same
        if id(src) not in A:
            F,todo,cg,why=_faces(src,force); A[id(src)]=todo,why
            if 'faces' not in rep or todo and not rep['retouched']: rep.update(faces=len(F),retouched=len(todo),strength=round(max((g['k'] for g,_ in todo),default=0.),3),why=why,face=_box(todo,pic) if todo else None)
            rep['cg']=max(rep.get('cg',0),cg)
        return A[id(src)]
    for i,lv in enumerate(levels):
        src=base if lv=='clean' else im; todo,why=faces(src)
        if i==0: tick(1); tick=_ticker('retouch',len(levels),progress,cancel)
        tick(i)
        if not todo: rep['skipped'][lv]=why; continue
        if lv in LEVELS and todo[0][1] is None: todo=[(g,moles(im,g)) for g,_ in todo]; A[id(src)]=todo,why        # clean finds the moles itself
        o=IMAGE_LEVELS[lv](src,todo,options)
        if each: each(lv,o,rep)
        else: out[lv]=o
    tick(len(levels)); return out,rep

def process_image(src,dst,level=IMAGE_DEFAULT,options=None,force=False,denoise=True,moles=image_moles,progress=None,cancel=None):
    """Retouch the image src and write dst in the same format. Return the log. If no face can be retouched, the log has output=None and no file is made."""
    pic=image.read(src)
    if os.path.splitext(dst)[1].lower() not in image.EXT[pic['format']]: raise ValueError('dst must end with '+' or '.join(image.EXT[pic['format']]))
    if os.path.exists(dst): raise FileExistsError(dst)
    out,rep=retouch_image(pic,[level],options,force,denoise,moles,progress,cancel)
    if out: image.write(dst,image.encode(pic,out[level]))
    return dict(input=os.path.basename(src),output=os.path.basename(dst) if out else None,level=level,width=pic['w'],height=pic['h'],**rep)

def frame(src,info,at):
    """Return the frame at the time `at` (seconds), or None."""
    k=_index(info,at)
    return next((im for j in(k,k-1,k-3,k-10) if j>=0 for im in itertools.islice(video.frames(src,info,j),1)),None)       # the frame count is an estimate, so the last frames can be missing

def _index(info,at): return max(0,min(round(at*info['fps']),info['n']-1) if info['n'] else round(at*info['fps']))
def _ticker(stage,total,progress,cancel):
    def tick(done=None):
        if cancel and cancel(): raise Cancelled
        if progress and done is not None: progress(stage,done,total)
    return tick
def _todo(S):                          # {frame: [(face, moles)]}
    d={}
    for s in S:
        for i,g in s['f'].items(): d.setdefault(i,[]).append((g,s['moles']))
    return d
def _box(todo,info):                   # largest face: center x, center y, width, as a part of the frame size
    p=max((g['p'][:468] for g,_ in todo),key=lambda p:np.ptp(p[:,0])); c=(p.min(0)+p.max(0))/2
    return [round(float(v),4) for v in(c[0]/info['w'],c[1]/info['h'],np.ptp(p[:,0])/info['w'])]
def _init(): cv2.setNumThreads(1)
def _fix(a):
    im,jobs,lv=a
    for g,ms in jobs: im=fix.work(im,g,lv,ms)
    return im
def imap(pool,fn,it,n,tick):           # limit the queued frames, so that long videos do not fill the memory
    s=threading.Semaphore(n); stop=threading.Event(); err=[]
    def gen():                         # this runs in a thread of the pool. An error here must go to the caller, or the pool waits forever
        try:
            for x in it:
                s.acquire()
                if stop.is_set(): return
                yield x
        except BaseException as e: err.append(e)
    R=pool.imap(fn,gen())
    try:
        while True:
            try: r=R.next(.2)
            except mp.TimeoutError: tick(); continue
            except StopIteration: break
            s.release(); yield r
        if err: raise err[0]
    finally: stop.set(); s.release()
def spans(d,fps):                      # {frame: reason} -> merged time ranges
    o=[]
    for i in sorted(d):
        if o and o[-1][1]==i-1 and o[-1][2]==d[i]: o[-1][1]=i
        else: o.append([i,i,d[i]])
    return [dict(start=round(a/fps,2),end=round((b+1)/fps,2),why=w) for a,b,w in o]
def analyse(source,info,jobs,skip,tick):       # source() returns the frames from the start. It is called twice
    ctx=mp.get_context('spawn'); R=[]; tick(0)
    with ctx.Pool(min(jobs,12),analyze.init) as P:
        for r in imap(P,analyze.one,enumerate(source()),48,tick): R.append(r); tick(len(R))
    if not R: raise Stop('decode','No frame could be decoded')
    S,C,note=track.segments(R,info['fps'],info['w'],info['h'],skip); n=len(R); del R
    want={}
    for s in S:
        for k in track.pick(s): want.setdefault(k,[]).append(s)
    if want:
        for i,im in enumerate(source()):
            tick()
            for s in want.get(i,()): s['ref'].append((im,s['f'][i]['p']))
            if i>=max(want): break
    for s in S: tick(); s['moles']=track.moles(s,s.pop('ref'))
    return S,C,note,n
