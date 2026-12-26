"""Self-check: before/after image, consecutive frames, flicker values, face similarity (OpenCV SFace, Apache 2.0).
To compare several versions of one video: python qa.py out.jpg original.mp4 version1.mp4 [version2.mp4 ...] [--at SECONDS,SECONDS]"""
import os,cv2,numpy as np,video,analyze,track
WARN,FAIL=12,20         # jump of the correction: above WARN, list the frame as a reminder. Above FAIL, the frame fails
def crop(im,p,n,pad=.18):
    a,b=p[:468].min(0),p[:468].max(0); s=n/((b-a).max()*(1+2*pad)); c=(a+b)/2; return cv2.warpAffine(im,np.float32([[s,0,n/2-c[0]*s],[0,s,n/2-c[1]*s]]),(n,n),flags=cv2.INTER_AREA if s<1 else cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)
def label(im,t): cv2.putText(im,t,(10,30),0,.8,(0,0,0),5); cv2.putText(im,t,(10,30),0,.8,(255,255,255),2); return im
class Same:                 # face similarity, 1 = the same
    def __init__(s): s.d=cv2.FaceDetectorYN.create(os.path.join(analyze.M,'face_detection_yunet_2023mar.onnx'),'',(400,400),.5); s.r=cv2.FaceRecognizerSF.create(os.path.join(analyze.M,'face_recognition_sface_2021dec.onnx'),'')
    def f(s,im): _,d=s.d.detect(im); return None if d is None else s.r.feature(s.r.alignCrop(im,max(d,key=lambda q:q[2]*q[3]))).copy()
    def __call__(s,a,b): a,b=s.f(a),s.f(b); return None if a is None or b is None else float(s.r.match(a,b,0))
def run(src,dst,info,S,C,base,tick=lambda done:None):
    own={}
    for s in S:
        for i,g in s['f'].items():
            if i not in own or np.ptp(g['p'][:,0])>np.ptp(own[i][0]['p'][:,0]): own[i]=(g,s)
    if not own: return dict(summary='No retouched frames, nothing to check')
    K=sorted(own); pickk=[K[j] for j in np.unique(np.linspace(0,len(K)-1,6).astype(int))]; dis=cv2.DISOpticalFlow_create(1); n=320; Y,X=np.mgrid[0:n,0:n].astype(np.float32)
    # consecutive frames: use the part of about one second with the most motion
    mv={i:float(np.linalg.norm(own[i][0]['p'].mean(0)-own[i-1][0]['p'].mean(0))) for i in K if i-1 in own and own[i][1] is own[i-1][1]}; W=24
    st=max(K,key=lambda i:sum(mv.get(j,-9) for j in range(i,i+W))) if mv else K[0]; T,seq,J,same=[],[],{},Same(); sims=[]; prev=None; N=0
    for i,(a,b) in enumerate(zip(video.frames(src,info),video.frames(dst,video.probe(dst)))):
        N+=1; tick(N); a=a[:b.shape[0],:b.shape[1]]
        if i not in own: prev=None; continue
        g,s=own[i]
        if i in pickk:
            x,y=crop(a,g['p'],480),crop(b,g['p'],480); T.append(np.vstack([label(x.copy(),f"{i/info['fps']:.2f}s"),y])); v=same(crop(a,g['p'],400,.4),crop(b,g['p'],400,.4)); sims+=[v] if v is not None else []
        if st<=i<st+W: seq.append(label(crop(b,g['p'],300),str(i)))
        if prev and prev[0] is s:                       # move the correction of the previous frame to this frame with optical flow. The remaining difference is flicker
            pa,pb=[crop(q,g['p'],n).astype(np.float32) for q in prev[1:]]; ca,cb=[crop(q,g['p'],n).astype(np.float32) for q in(a,b)]; gy=lambda q:cv2.cvtColor(q.astype(np.uint8),6)
            f=dis.calc(gy(ca),gy(pa),None); w=lambda q:cv2.remap(q,X+f[...,0],Y+f[...,1],1,borderMode=1); B=lambda q:cv2.GaussianBlur(q,(0,0),1.5)
            da,db=np.abs(B(w(pa)-ca)).mean(2),np.abs(B(w(pb)-cb)).mean(2); e=cv2.GaussianBlur(np.abs(w(pb-pa)-(cb-ca)).mean(2),(0,0),3); q=slice(40,280); J[i]=(float(da[q,q].mean()),float(db[q,q].mean()),float(e[q,q].max()))
        prev=(s,a,b)
    cv2.imwrite(base+'-compare.jpg',np.hstack(T),[1,92])
    while len(seq)%8: seq.append(np.zeros((300,300,3),np.uint8))
    cv2.imwrite(base+'-frames.jpg',np.vstack([np.hstack(seq[k:k+8]) for k in range(0,len(seq),8)]),[1,90])
    R=np.array(list(J.values())) if J else np.zeros((1,3)); bad=[i for i in J if J[i][2]>FAIL]; warn=[i for i in J if WARN<J[i][2]<=FAIL]; r=dict(frames_out=N,flicker_before=round(float(R[:,0].mean()),2),flicker_after=round(float(R[:,1].mean()),2),max_jump=round(float(R[:,2].max()),1),max_jump_at=round(max(J,key=lambda i:J[i][2])/info['fps'],2) if J else None,fail_frames={i:round(J[i][2],1) for i in bad},warn_frames={i:round(J[i][2],1) for i in warn},same_face=round(min(sims),3) if sims else None)
    r['summary']=f"flicker {r['flicker_before']} before, {r['flicker_after']} after (no increase = no added flicker); lowest face similarity {r['same_face']}; jumps above {FAIL} (fail): {len(bad)} frames {bad or ''}; jumps {WARN}-{FAIL} (check): {len(warn)} frames {warn or ''}"+('. Look at these frames one by one' if bad or warn else ''); return r
if __name__=='__main__':
    import sys
    a=sys.argv[1:]; at=None
    if '--at' in a: k=a.index('--at'); at=[float(x) for x in a[k+1].split(',')]; del a[k:k+2]
    if '-h' in a or '--help' in a: print(__doc__); raise SystemExit(0)
    if len(a)<3: print(__doc__); raise SystemExit(1)
    if os.path.exists(a[0]): raise SystemExit('The output image already exists and will not be overwritten')
    analyze.check(); inf=[video.probe(v) for v in a[1:]]; n=inf[0]['n']; fps=inf[0]['fps']; at=at or [n/fps*(k+.5)/6 for k in range(6)]; K=[round(t*fps) for t in at]; T=[]; analyze.init()
    for i,fr in enumerate(zip(*[video.frames(v,q) for v,q in zip(a[1:],inf)])):
        if i not in K: continue
        F=[f for f in analyze.one((i,fr[0]))[2] if f['p'] is not None]
        if not F: print(f'{i/fps:.2f}s: no face, skipped'); continue
        p=max(F,key=lambda f:np.ptp(f['p'][:,0]))['p']; T.append(np.hstack([label(crop(x,p,600),(f'{i/fps:.2f}s ' if j==0 else '')+os.path.splitext(os.path.basename(v))[0][-26:]) for j,(x,v) in enumerate(zip(fr,a[1:]))]))
    cv2.imwrite(a[0],np.vstack(T),[1,93])
