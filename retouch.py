#!/usr/bin/env python
"""Face retouch for finished videos: python retouch.py video.mp4 [--level light|medium|heavy]. See README.md"""
import argparse,os,sys,time
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE)
import core
ALIAS={'轻':'light','中':'medium','重':'heavy'}
def used(dst): return next((p for p in(dst,*(dst[:-4]+x for x in('.json','-compare.jpg','-frames.jpg'))) if os.path.exists(p)),None)
def main():
    ap=argparse.ArgumentParser(description='Reduce smile lines and under-eye lines in a video. The output goes next to the input. Existing files are never overwritten.'); ap.add_argument('video',help='input video'); ap.add_argument('-l','--level',default=core.DEFAULT,help=f'light, medium or heavy (default: {core.DEFAULT})')
    ap.add_argument('-o','--out',metavar='FILE.mp4',help='output file (default: <video>-retouch.mp4)'); ap.add_argument('--skip',action='append',default=[],metavar='START-END',help='do not retouch this time range, in seconds, e.g. 2.0-3.5. You can use it more than once'); ap.add_argument('--crf',type=int,default=16,help='H.264 quality, lower is better (default: 16)'); ap.add_argument('-j','--jobs',type=int,default=core.JOBS,help='number of worker processes'); ap.add_argument('--no-qa',action='store_true',help='do not make the comparison images and the self-check')
    a=ap.parse_args(); lv=ALIAS.get(a.level,a.level)
    if lv not in core.LEVELS: ap.error('--level must be light, medium or heavy')
    try: skip=[tuple(float(x) for x in s.split('-')) for s in a.skip]; assert all(len(s)==2 and s[0]<s[1] for s in skip)
    except Exception: ap.error('--skip must be START-END in seconds, e.g. 2.0-3.5')
    src=os.path.abspath(a.video); base=os.path.splitext(src)[0]
    if a.out: dst=os.path.abspath(a.out)
    else:
        dst=f'{base}-retouch.mp4'; k=2
        while used(dst): dst=f'{base}-retouch-{k}.mp4'; k+=1
    if not dst.endswith('.mp4'): ap.error('the output file name must end with .mp4')
    if used(dst): raise SystemExit(f'This file already exists and will not be overwritten: {used(dst)}')
    t0=time.time(); rep=core.process(src,dst,lv,skip,a.crf,a.jobs,not a.no_qa)
    if not rep['output']:
        print(f'No new file was made. Use the original video: {src}\nReason: the video has no real human face that the tool can retouch')
        for x in rep['skipped'][:20]: print(f"  {x['start']:.2f}-{x['end']:.2f}s {x['why']}")
        for x in rep['warnings']: print('  Warning: '+x)
        return
    print(f"Done ({lv}): {dst}\n{rep['frames']} frames, {rep['retouched']} retouched ({rep['full_strength']} at full strength), {time.time()-t0:.0f} s")
    for x in rep['skipped']: print(f"  {x['start']:.2f}-{x['end']:.2f}s reduced or skipped: {x['why']}")
    for x in rep['warnings']: print('  Warning: '+x)
    if 'qa' in rep: print('  Self-check: '+rep['qa']['summary'])
if __name__=='__main__': main()
