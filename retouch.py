#!/usr/bin/env python
"""Face retouch for finished videos and images: python retouch.py video.mp4 [--level light|medium|heavy], or python retouch.py photo.png [--strength 0-1]. See README.md"""
import argparse,os,sys,time
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE)
import core,image
ALIAS={'净肤':'clean','轻':'light','中':'medium','重':'heavy'}
def used(dst): return next((p for p in(dst,*(dst[:-4]+x for x in('.json','-compare.jpg','-frames.jpg'))) if os.path.exists(p)),None)
def names(list): return ', '.join(list[:-1])+(' or ' if len(list)>1 else '')+list[-1]
FORCE='If the person is realistic, run the command again with --force-face'
def one_image(ap,a,lv,fmt,options):
    src=os.path.abspath(a.video); base,ext=os.path.splitext(src); good=image.EXT.get(fmt,('.png',)); ext=ext if ext.lower() in good else good[0]
    if a.out: dst=os.path.abspath(a.out)
    else:
        dst=f'{base}-retouch{ext}'; k=2
        while os.path.exists(dst): dst=f'{base}-retouch-{k}{ext}'; k+=1
    if fmt in image.EXT and not dst.lower().endswith(good): ap.error(f"the input is a {fmt} image, so the output file name must end with {' or '.join(good)}")
    if os.path.exists(dst): raise SystemExit(f'This file already exists and will not be overwritten: {dst}')
    t0=time.time(); rep=core.process_image(src,dst,lv,options,a.force_face,not a.no_denoise)
    if not rep['output']: print(f"No new file was made. Use the original image: {src}\nReason: the image has no real human face that the tool can retouch ({rep['why']})"+(f'\n{FORCE}' if rep['cg'] else ''))
    else:
        print(f"Done ({lv}{'' if a.strength is None else f', strength {a.strength:g}'}): {dst}\nFaces retouched: {rep['retouched']} of {rep['faces']}, {time.time()-t0:.0f} s")
        if rep['why'] and not rep['cg']: print(f"  Some faces are reduced or skipped: {rep['why']}")
        if (rep['grain'] or {}).get('denoised'): print('  The image has grain, noise or JPEG blocks. The tool removed them from the full image, not only from the face. To keep them, use --no-denoise')
        if rep['cg']: print(f"  Skipped, because they look like a cartoon or CG face: {rep['cg']}. {FORCE}")
        if rep['aigc']: print('  The output keeps the AIGC label (GB 45438)')
        if rep['ai']: print(f"  The output keeps the mark for AI-made images (IPTC DigitalSourceType: {rep['ai']})")
    for x in rep['warnings']: print('  Warning: '+x)
def main():
    ap=argparse.ArgumentParser(description='Reduce smile lines and under-eye lines in a video, or clean the skin in an image (PNG or JPEG). The output goes next to the input. Existing files are never overwritten.'); ap.add_argument('video',metavar='file',help='input video or image'); ap.add_argument('-l','--level',help=f'video: {names(core.LEVELS)} (default: {core.DEFAULT}). Image: {names(list(core.IMAGE_LEVELS))} (default: {core.IMAGE_DEFAULT})'); ap.add_argument('--strength',type=float,metavar='0-1',help='only for an image at the clean level: how much of the change to use (default: 1, standard). 0.6 is soft: use it for faces with deep lines or a beard'); ap.add_argument('--no-denoise',action='store_true',help='only for an image at the clean level: keep film grain, noise and JPEG blocks. Without this option, the tool measures them and, if they are strong, removes them from the full image'); ap.add_argument('--force-face',action='store_true',help='image only: also retouch a face that looks like a cartoon or CG face. Some AI-generated people with large eyes look like this to the tool')
    ap.add_argument('-o','--out',metavar='FILE',help='output file (default: <video>-retouch.mp4. For an image: <image>-retouch with .png or .jpg, the same format as the input)'); ap.add_argument('--skip',action='append',default=[],metavar='START-END',help='video only: do not retouch this time range, in seconds, e.g. 2.0-3.5. You can use it more than once'); ap.add_argument('--crf',type=int,default=16,help='video only: H.264 quality, lower is better (default: 16)'); ap.add_argument('-j','--jobs',type=int,default=core.JOBS,help='video only: number of worker processes'); ap.add_argument('--no-qa',action='store_true',help='video only: do not make the comparison images and the self-check')
    a=ap.parse_args(); fmt=image.kind(a.video); lv=ALIAS.get(a.level,a.level) or(core.IMAGE_DEFAULT if fmt else core.DEFAULT); levels=list(core.IMAGE_LEVELS if fmt else core.LEVELS)
    if lv not in levels: ap.error((f'the level {lv} is for images only. For a video, use ' if lv in core.IMAGE_LEVELS else '--level must be ')+names(levels))
    if fmt and a.skip: ap.error('--skip is for videos only')
    if a.strength is not None:
        if not fmt: ap.error('--strength is for images only')
        if lv not in core.ADJUSTABLE: ap.error('--strength works only with the level '+names(core.ADJUSTABLE))
    if a.no_denoise and not fmt: ap.error('--no-denoise is for images only')
    if a.no_denoise and lv!='clean': ap.error('--no-denoise works only with the level clean')
    if a.force_face and not fmt: ap.error('--force-face is for images only')
    try: options=core.clean_options(**({} if a.strength is None else dict(strength=a.strength)))
    except ValueError as e: ap.error(f'--{e}')
    if fmt: return one_image(ap,a,lv,fmt,options)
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
