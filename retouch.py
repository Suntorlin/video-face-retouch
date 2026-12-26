#!/usr/bin/env python
"""Face retouch for finished videos: python retouch.py video.mp4 [--level light|medium|heavy]. See README.md"""
import argparse,os,sys,time,json,threading,multiprocessing as mp
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE)
import cv2,numpy as np
import video,analyze,track,fix
ALIAS={'轻':'light','中':'medium','重':'heavy'}
def _init(): cv2.setNumThreads(1)
def _fix(a):
    im,jobs,lv=a
    for g,ms in jobs: im=fix.work(im,g,lv,ms)
    return im
def imap(pool,fn,it,n):                # limit the queued frames, so that long videos do not fill the memory
    s=threading.Semaphore(n)
    def gen():
        for x in it: s.acquire(); yield x
    for r in pool.imap(fn,gen()): s.release(); yield r
def spans(d,fps):                      # {frame: reason} -> merged time ranges
    o=[]
    for i in sorted(d):
        if o and o[-1][1]==i-1 and o[-1][2]==d[i]: o[-1][1]=i
        else: o.append([i,i,d[i]])
    return [dict(start=round(a/fps,2),end=round((b+1)/fps,2),why=w) for a,b,w in o]
def used(dst): return next((p for p in(dst,*(dst[:-4]+x for x in('.json','-compare.jpg','-frames.jpg'))) if os.path.exists(p)),None)
def analyse(src,info,jobs,skip=()):
    ctx=mp.get_context('spawn')
    with ctx.Pool(min(jobs,12),analyze.init) as P: R=list(imap(P,analyze.one,enumerate(video.frames(src,info)),48))
    if not R: raise SystemExit('No frame could be decoded')
    S,C,note=track.segments(R,info['fps'],info['w'],info['h'],skip); n=len(R); del R
    want={}
    for s in S:
        for k in track.pick(s): want.setdefault(k,[]).append(s)
    if want:
        for i,im in enumerate(video.frames(src,info)):
            for s in want.get(i,()): s['ref'].append((im,s['f'][i]['p']))
            if i>=max(want): break
    for s in S: s['moles']=track.moles(s,s.pop('ref'))
    return S,C,note,n
def main():
    ap=argparse.ArgumentParser(description='Reduce smile lines and under-eye lines in a video. The output goes next to the input. Existing files are never overwritten.'); ap.add_argument('video',help='input video'); ap.add_argument('-l','--level',default='medium',help='light, medium or heavy (default: medium)')
    ap.add_argument('-o','--out',metavar='FILE.mp4',help='output file (default: <video>-retouch.mp4)'); ap.add_argument('--skip',action='append',default=[],metavar='START-END',help='do not retouch this time range, in seconds, e.g. 2.0-3.5. You can use it more than once'); ap.add_argument('--crf',type=int,default=16,help='H.264 quality, lower is better (default: 16)'); ap.add_argument('-j','--jobs',type=int,default=max(2,(os.cpu_count() or 4)*3//4),help='number of worker processes'); ap.add_argument('--no-qa',action='store_true',help='do not make the comparison images and the self-check')
    a=ap.parse_args(); lv=ALIAS.get(a.level,a.level)
    if lv not in fix.LEVEL: ap.error('--level must be light, medium or heavy')
    try: skip=[tuple(float(x) for x in s.split('-')) for s in a.skip]; assert all(len(s)==2 and s[0]<s[1] for s in skip)
    except Exception: ap.error('--skip must be START-END in seconds, e.g. 2.0-3.5')
    src=os.path.abspath(a.video); base=os.path.splitext(src)[0]
    if a.out: dst=os.path.abspath(a.out)
    else:
        dst=f'{base}-retouch.mp4'; k=2
        while used(dst): dst=f'{base}-retouch-{k}.mp4'; k+=1
    if not dst.endswith('.mp4'): ap.error('the output file name must end with .mp4')
    if used(dst): raise SystemExit(f'This file already exists and will not be overwritten: {used(dst)}')
    analyze.check(); t0=time.time(); info=video.probe(src); S,C,note,n=analyse(src,info,a.jobs,skip); t1=time.time()
    jobs={}
    for s in S:
        for i,g in s['f'].items(): jobs.setdefault(i,[]).append((g,s['moles']))
    if not jobs:
        print(f'No new file was made. Use the original video: {src}\nReason: the video has no real human face that the tool can retouch')
        for x in spans(note,info['fps'])[:20]: print(f"  {x['start']:.2f}-{x['end']:.2f}s {x['why']}")
        return
    ctx=mp.get_context('spawn'); wr=video.Writer(src,dst,info,a.crf)
    try:
        with ctx.Pool(a.jobs,_init) as P:
            for im in imap(P,_fix,((im,jobs.get(i,[]),lv) for i,im in enumerate(video.frames(src,info))),a.jobs*3): wr.write(im)
        wr.close()
    except BaseException: wr.abort(); raise
    t2=time.time(); full=sum(1 for i in jobs if max(g['k'] for g,_ in jobs[i])>=.999)
    rep=dict(input=os.path.basename(src),output=os.path.basename(dst),level=lv,frames=n,fps=info['fps'],retouched=len(jobs),full_strength=full,cuts=[round(c/info['fps'],2) for c in sorted(C)],segments=[dict(start=round(s['a']/info['fps'],2),end=round((s['b']+1)/info['fps'],2),moles=len(s['moles'])) for s in S],skipped=spans(note,info['fps']),seconds=dict(analyse=round(t1-t0,1),retouch=round(t2-t1,1)),warnings=[])
    if info['c2pa']: rep['warnings'].append('The input has C2PA content credentials. Re-encoding makes them invalid. If the video is AI-generated, label it by hand when you publish it')
    if info['vfr']: rep['warnings'].append('The input has a variable frame rate. The output has a constant frame rate')
    if not a.no_qa:
        import qa; rep['qa']=qa.run(src,dst,info,S,C,dst[:-4]); rep['seconds']['qa']=round(time.time()-t2,1)
    json.dump(rep,open(dst[:-4]+'.json','w'),ensure_ascii=False,indent=1)
    print(f"Done ({lv}): {dst}\n{n} frames, {len(jobs)} retouched ({full} at full strength), {time.time()-t0:.0f} s")
    for x in rep['skipped']: print(f"  {x['start']:.2f}-{x['end']:.2f}s reduced or skipped: {x['why']}")
    for x in rep['warnings']: print('  Warning: '+x)
    if 'qa' in rep: print('  Self-check: '+rep['qa']['summary'])
if __name__=='__main__': main()
