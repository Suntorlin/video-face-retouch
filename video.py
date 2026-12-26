"""Video input and output with ffmpeg only (no ffprobe). Decode and encode use the same color matrix, so untouched pixels keep their color."""
import os,re,shutil,subprocess,numpy as np
FF=os.environ.get('FFMPEG') or shutil.which('ffmpeg')
class Stop(SystemExit):      # a problem that the user can solve. The command line prints the text. The web page uses the kind
    def __init__(s,kind,text): super().__init__(text); s.kind=kind
def probe(path):
    if not FF: raise Stop('no_ffmpeg','ffmpeg not found. Install ffmpeg 5.1 or later, or set the FFMPEG environment variable to its path')
    if not os.path.isfile(path): raise Stop('no_file',f'File not found: {path}')
    e=subprocess.run([FF,'-hide_banner','-i',path],capture_output=True,text=True,errors='replace').stderr
    v=next((l for l in e.splitlines() if 'Video:' in l and 'attached pic' not in l),None)
    if not v: raise Stop('not_video',f'Not a readable video: {path}')
    f=re.search(r'([\d.]+) fps',v); r=re.search(r'([\d.]+k?) tbr',v)
    if not f: raise Stop('not_video','Could not read the frame rate')
    num=lambda s:float(s[:-1])*1000 if s.endswith('k') else float(s)
    fps=num(f[1]); tbr=num(r[1]) if r else fps
    if re.search('smpte2084|arib-std-b67',v): raise Stop('hdr','This is an HDR video. The tool supports SDR only. Convert the video to SDR first')
    # use the PNG of the first frame to get the real size after rotation
    p=subprocess.run([FF,'-v','error','-i',path,'-map','0:v:0','-frames:v','1','-f','image2pipe','-c:v','png','-'],capture_output=True).stdout
    if p[:8]!=b'\x89PNG\r\n\x1a\n': raise Stop('decode','Could not decode the first frame')
    w,h=int.from_bytes(p[16:20],'big'),int.from_bytes(p[20:24],'big')
    tag=re.search(r'yuv\w+\(([^)]*)\)',v); tag=tag[1] if tag else ''
    full='pc' in tag.split(',')[0]; cs=next((t for t in('bt709','bt470bg','smpte170m') if t in tag),None)
    dur=re.search(r'Duration: (\d+):(\d+):([\d.]+)',e); n=int((int(dur[1])*3600+int(dur[2])*60+float(dur[3]))*fps+.5) if dur else 0
    snap={23.98:'24000/1001',29.97:'30000/1001',59.94:'60000/1001'}
    with open(path,'rb') as fh: c2pa=any(b'c2pa' in b for b in iter(lambda:fh.read(1<<24),b''))
    return dict(w=w,h=h,fps=fps,rate=snap.get(round(fps,2),f'{fps:g}'),vfr=abs(tbr-fps)/fps>.02,cs=cs,full=full,n=n,audio='Audio:' in e,c2pa=c2pa)
def _mat(i): return i['cs'] if i['cs']=='bt709' else ('bt601' if i['cs'] else ('bt709' if min(i['w'],i['h'])>=720 else 'bt601'))
def frames(path,i,start=0):     # start: number of the first frame
    m=_mat(i); cmd=[FF,'-v','error',*(['-ss',f"{(start-.25)/i['fps']:.6f}"] if start else []),'-i',path,'-map','0:v:0','-vf',f"scale=in_color_matrix={m}:in_range={'pc' if i['full'] else 'tv'}:flags=accurate_rnd+full_chroma_int+bicubic,format=bgr24",'-fps_mode','cfr','-r',i['rate'],'-f','rawvideo','-']
    p=subprocess.Popen(cmd,stdout=subprocess.PIPE,bufsize=1<<24); s=i['w']*i['h']*3
    try:
        while True:
            b=p.stdout.read(s)
            if len(b)<s: break
            yield np.frombuffer(b,np.uint8).reshape(i['h'],i['w'],3)
    except GeneratorExit: p.kill(); p.wait(); raise      # the caller stopped early: end quietly
    if p.wait()!=0: raise Stop('decode','ffmpeg failed while decoding')
def damaged(path,i,n):           # n: number of frames that were read. True if clearly fewer than the file states, and ffmpeg reports errors. A sound track that is longer than the picture gives no error
    if i['n']-n<=max(5,.02*i['n']): return False
    p=subprocess.Popen([FF,'-v','error','-i',path,'-map','0:v:0','-f','null','-'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try: return bool(p.stderr.read(1))
    finally: p.kill(); p.wait(); p.stderr.close()
class Writer:
    def __init__(s,src,dst,i,crf=16):
        m=_mat(i); W,H=i['w']//2*2,i['h']//2*2; s.tmp=f'{dst[:-4]}.part{os.getpid()}.mp4'; s.dst=dst
        tags=['-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709'] if m=='bt709' else ['-colorspace','smpte170m','-color_primaries','smpte170m','-color_trc','smpte170m']
        s.p=subprocess.Popen([FF,'-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f"{i['w']}x{i['h']}",'-r',i['rate'],'-i','-','-i',src,'-map','0:v','-map','1:a?','-map_metadata','1','-map_chapters','-1',
          '-vf',f'crop={W}:{H}:0:0,scale=out_color_matrix={m}:out_range=tv:flags=accurate_rnd+full_chroma_int+bicubic,format=yuv420p','-c:v','libx264','-crf',str(crf),'-preset','slow',*tags,'-c:a','copy','-movflags','+faststart+use_metadata_tags',s.tmp],stdin=subprocess.PIPE)
    def write(s,f): s.p.stdin.write(f.tobytes())
    def close(s):
        s.p.stdin.close()
        if s.p.wait()!=0: raise Stop('encode','ffmpeg failed while encoding')
        os.link(s.tmp,s.dst); os.unlink(s.tmp)      # link does not overwrite: it fails if the target exists
    def abort(s):
        s.p.kill(); s.p.wait()
        if os.path.exists(s.tmp): os.unlink(s.tmp)
