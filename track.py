"""Join the per-frame results into segments (one face, no cut), smooth the landmarks, set the strength of each frame, and find the fixed moles."""
import cv2,numpy as np
from scipy.spatial import Delaunay
from analyze import SEG,OVAL
ramp=lambda x,a,b:float(np.clip((x-a)/(b-a),0,1))
GS=2.5                      # temporal smoothing of the eye protection (frames)
FADE=8                      # number of frames for the fade in and fade out
EYE=lambda p:((p[33]+p[133])/2,(p[362]+p[263])/2)
def iou(a,b):
    x0,y0=np.maximum(a[:2],b[:2]); x1,y1=np.minimum(a[2:],b[2:]); i=max(0,x1-x0)*max(0,y1-y0); s=lambda t:(t[2]-t[0])*(t[3]-t[1]); return i/(s(a)+s(b)-i+1e-6)
def cuts(R):                # hard cut: the thumbnails of two consecutive frames differ a lot, and clearly more than the frames nearby
    T=np.stack([r[1] for r in R]).astype(np.float32); d=np.abs(np.diff(T,axis=0)).mean((1,2,3)); C=set()
    for i,v in enumerate(d):
        nb=np.r_[d[max(0,i-4):i],d[i+1:i+5]]
        if v>14 and v>2.5*(np.median(nb) if len(nb) else 0)+4: C.add(i+1)
    return C
def quality(f):             # can this frame be retouched, judged alone? Returns 0-1 and the reason
    p=f['p']; a,b=EYE(p); u=float(np.linalg.norm(b-a)); f['u']=u
    q={'face too small':ramp(p[OVAL][:,0].max()-p[OVAL][:,0].min(),70,110),'head turned too far':1-ramp(abs(f['yaw']),32,46),'head too low or too high':1-ramp(abs(f['pitch']-6),30,42),
       'uncertain detection':ramp(f['score'],.62,.78),'face covered or not like real skin':ramp(f['skin'],.40,.55),'hand over the face':1-ramp(f['hand'],.10,.25),'black-and-white or unusual color':ramp(f['sat'],12,28)}
    k=min(q,key=q.get); return q[k],k
def toon(F):                # cartoon or CG face: very wide eyes and a very short nose. Returns (eye opening, nose length) for the segment
    F=[f for f in F if abs(f['yaw'])<28] or F; E=[]
    for f in F: p=f['p']; d=lambda a,b:np.linalg.norm(p[a]-p[b]); a,b=EYE(p); u=np.linalg.norm(b-a); E.append((max(d(159,145),d(386,374))/u,d(168,2)/u))
    return np.percentile(E,60,axis=0)
def smooth(p,s):            # Gaussian smoothing over time, edges repeated
    r=np.arange(-4,5); w=np.exp(-r**2/(2*s*s)); w/=w.sum(); n=len(p); p=np.asarray(p,np.float32)
    return sum(wi*p[np.clip(np.arange(n)+ri,0,n-1)] for ri,wi in zip(r,w))
def sag(p):                 # How much the lower eyelid curves down. Closed eyes and eyes that look down are both only a slit. The lower lid is curved when the eyes look down, and almost flat in a smile with closed eyes
    ex=p[263]+p[362]-p[33]-p[133]; ex=ex/np.linalg.norm(ex); ey=np.array([-ex[1],ex[0]])
    return float(np.mean([(p[list(D)].mean(0)-(p[a]+p[b])/2)@ey/np.linalg.norm(p[a]-p[b]) for a,b,D in((33,133,(145,144,153)),(263,362,(374,373,380)))]))
def segments(R,fps,W,H,skip=(),cg=True):       # cg=False: do not skip cartoon and CG faces
    C=cuts(R); live,done=[],[]; note=[]
    for i,_,F in R:
        if i in C: done+=live; live=[]
        F=[f for f in F if f['p'] is not None]; used=set()
        for t in sorted(live,key=lambda t:-len(t['f'])):
            l=max(t['f']); c=[(iou(t['f'][l]['box'],f['box']),j) for j,f in enumerate(F) if j not in used]
            if c and max(c)[0]>.25: j=max(c)[1]; used.add(j); t['f'][i]=F[j]
        for j,f in enumerate(F):
            if j not in used: live.append(dict(f={i:f},cut0=i in C or i==0))
        for t in [t for t in live if i-max(t['f'])>3]: live.remove(t); done.append(t)
    done+=live; S=[]; n=len(R)
    for t in done: t['toon']=toon(list(t['f'].values()))
    big=[t for t in done if len(t['f'])>=4 and ((t['toon'][0]>.17 and t['toon'][1]<.72) or t['toon'][0]>.24)] if cg else []; cartoon={id(t) for t in big}|({id(t) for t in done if t['toon'][1]<.70 or t['toon'][0]>.20} if big else set())
    for t in done:
        K=sorted(t['f']); a,b=K[0],K[-1]
        if len(K)<4: note+=[(k,'face visible too briefly') for k in K]; continue
        idx=list(range(a,b+1)); Q=[];why={}
        full=[]
        for i in idx:       # 1-3 missing frames: interpolate the landmarks from the frames before and after
            if i in t['f']: f=dict(t['f'][i]); q,k=quality(f)
            else:
                l=max(k for k in K if k<i); r=min(k for k in K if k>i); m=(i-l)/(r-l); f=dict(t['f'][l]); g=t['f'][r]; f['p']=f['p']*(1-m)+g['p']*m
                f['A']=f['A']*(1-m)+g['A']*m; q0,k=quality(f); q1,_=quality(g); q=min(q0,q1); f['gap']=1
            f['q0']=q; Q.append(q); full.append(f); why[i]=k
        # motion blur or transition blur: compare with the sharp frames of the same segment within 1 second before and after
        sh=np.array([f['sharp'] for f in full]); w=int(fps)
        for j,i in enumerate(idx):
            r=sh[j]/np.percentile(sh[max(0,j-w):j+w+1],80); mv=0
            if 0<j<len(idx)-1: mv=np.linalg.norm(full[j+1]['p'].mean(0)-full[j-1]['p'].mean(0))/2/full[j]['u']
            v=min(ramp(r,.30,.50),1-ramp(mv,.45,.8))
            if v<Q[j]: Q[j]=v; why[i]='blur or transition'
            if any(s<=i/fps<e for s,e in skip): Q[j]=0; why[i]='skipped by --skip'
        Q=np.array(Q)
        # not a real person: most frames of the segment do not look like real skin, so skip the full segment
        if np.median([f['skin'] for f in full])<.5 or np.median([f['score'] for f in full])<.7: Q[:]=0; why={i:'not like a real face, segment skipped' for i in idx}
        if id(t) in cartoon: Q[:]=0; why={i:'cartoon or CG face, segment skipped' for i in idx}
        # Fade: the strength changes by 1/FADE per frame at most. No fade at hard cuts or at the start and end of the video
        s=Q.copy(); s[s<.15]=0
        L=[] if t['cut0'] else [0.]*1; Rr=[] if (b+1 in C or b==n-1) else [0.]
        z=np.r_[L,s,Rr]
        for j in range(1,len(z)): z[j]=min(z[j],z[j-1]+1/FADE)
        for j in range(len(z)-2,-1,-1): z[j]=min(z[j],z[j+1]+1/FADE)
        z=z[len(L):len(L)+len(s)]
        p=np.stack([f['p'] for f in full]); m=p.mean(1,keepdims=True); p=smooth(p-m,1.2)+m     # smooth only the jitter of the face shape. The position of the full face stays as in the current frame
        sm=lambda k:smooth([f[k] for f in full],2)
        look,blink,pit,smile,sq=sm('look'),sm('blink'),sm('pitch'),sm('smile'),sm('squint')
        if z.max()<=0: note+=[(i,why[i]) for i in idx]; continue
        sg=smooth(np.stack([np.dstack([f['seg'],f['cloth']]) for f in full]),1.0).astype(np.uint8); G={}
        # Protection of the lashes and the lower lid line (guard), and really closed eyes (closed). If it is not clear, assume that the eyes look down, and protect. Smoothed over time, so that nothing jumps when the eyes open or close
        ls=np.array([ramp(max(look[j],blink[j]*.9),.30,.58) for j in range(len(idx))]); dw=np.array([ramp(max(look[j],blink[j]*.9),.20,.45) for j in range(len(idx))]); tl=np.array([ramp(q,17,23) for q in pit]); ca=np.array([ramp(sag(q),.040,.052) for q in p])
        smi=np.array([ramp(a_,.68,.95)*ramp(b_,.35,.55) for a_,b_ in zip(smile,sq)]); guard=smooth(dw*np.maximum(ca,tl),GS); closed=smooth(ls*(1-tl)*(1-smi)*(1-ca),1.)
        for j,i in enumerate(idx):
            if z[j]<1: note.append((i,why[i] if Q[j]<1 else 'fade'))
            if z[j]<=0: continue
            G[i]=dict(p=p[j],k=float(z[j]),lash=ramp(max(look[j],blink[j]*.9),.30,.58),guard=float(guard[j]),closed=float(closed[j]),tilt=ramp(pit[j],17,23),smile=ramp(smile[j],.68,.95)*ramp(sq[j],.35,.55),seg=sg[j],A=full[j]['A'])
        S.append(dict(a=a,b=b,f=G,moles=None,ref=[]))
    seen={}
    for i,w in note: seen.setdefault(i,w)
    for i,_,F in R:
        if not F: seen[i]='no face found'
        elif i not in seen and not any(i in s['f'] for s in S): seen[i]=next((f['why'] for f in F if f['why']),'not retouched')
    return S,C,seen
# --- Moles: map the sampled frames of a segment to one standard face and take the median. Only a small dark point that stays in the same position is a mole (the median removes hair strands and noise)
N=640; U0=190.
class Canon:
    def __init__(s,S):
        P=[]
        for g in list(S['f'].values()):
            a,b=EYE(g['p']); u=np.linalg.norm(b-a); ex=(b-a)/u; R=np.float32([[ex[0],ex[1]],[-ex[1],ex[0]]]); P.append((g['p']-(a+b)/2)@R.T/u)
        s.c=np.mean(P,0)[:468]*U0+[N/2,N*.36]; s.t=Delaunay(s.c); y,x=np.mgrid[0:N,0:N]; q=np.stack([x,y],-1).reshape(-1,2).astype(np.float64)
        s.i=s.t.find_simplex(q); s.v,s.w=s.bary(q,s.i)
    def bary(s,q,i):
        T=s.t.transform[i]; b=np.einsum('nij,nj->ni',T[:,:2],q-T[:,2]); return s.t.simplices[i],np.c_[b,1-b.sum(1)]
    def flat(s,im,p):       # image -> standard face
        m=(p[s.v]*s.w[...,None]).sum(1).astype(np.float32); m[s.i<0]=-9; m=m.reshape(N,N,2); return cv2.remap(im,m[...,0],m[...,1],cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
def pick(S,n=36):           # select the frames for the mole search
    K=[k for k,g in S['f'].items() if g['k']>.6 and np.linalg.norm(np.subtract(*EYE(g['p'])))>75]
    return [K[j] for j in np.unique(np.linspace(0,len(K)-1,min(n,len(K))).astype(int))] if len(K)>=6 else []
def el(r): r=max(1,int(round(r))); return cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*r+1,)*2)
def moles(S,ims):           # ims: [(image, landmarks)]. Search in several time slices and merge the results: when the head turns a lot, the landmarks shift a little, and one median over the full segment would remove the moles
    if len(ims)<6: return []
    c=Canon(S); m=max(1,len(ims)//12); O=[]
    for j in range(m):
        for o in _moles(c,ims[j*len(ims)//m:(j+1)*len(ims)//m]):
            if all(np.linalg.norm(o[1]-q[1])>.06*U0 for q in O): O.append(o)
    R=[]
    for pk,xy,r in sorted(O,key=lambda o:-o[0])[:12]:
        i=c.t.find_simplex(xy[None]); v,w=c.bary(xy[None],i); R.append((v[0],w[0],r,round(pk,3)))
    return R
def _moles(c,ims):
    G=lambda a,s:cv2.GaussianBlur(a,(0,0),s)
    Y=np.stack([c.flat(cv2.cvtColor(im,6),p) for im,p in ims]).astype(np.float32); D=[]
    for y in Y:
        y=G(y,1.2); L=G(cv2.morphologyEx(y,cv2.MORPH_CLOSE,el(7)),2); D.append((L-y)/np.maximum(L,30))
    D=np.median(D,0); lin=np.zeros_like(D)          # remove long shapes (lines, loose hair)
    for a in np.arange(0,180,15):
        k=np.zeros((25,25),np.uint8); v=12*np.array([np.cos(np.radians(a)),np.sin(np.radians(a))]); cv2.line(k,tuple(np.int32(np.round(12-v))),tuple(np.int32(np.round(12+v))),1,1); lin=np.maximum(lin,cv2.morphologyEx(D.astype(np.float32),cv2.MORPH_OPEN,k))
    d=D-lin; q=c.c; ok=np.zeros((N,N),np.uint8); cv2.fillPoly(ok,[np.int32(q[OVAL])],1); ok=cv2.erode(ok,el(12))
    from fix import EL,ER,LIPS,BL,BR,NOSTRIL
    for ids,r in((EL,17),(ER,17),(LIPS,18),(BL,12),(BR,12),(NOSTRIL,10)): h=cv2.fillPoly(np.zeros((N,N),np.uint8),[cv2.convexHull(np.int32(q[ids]))],1); ok[cv2.dilate(h,el(r))>0]=0
    for e in(33,263): cv2.circle(ok,tuple(int(t) for t in q[e]),int(.3*U0),0,-1)      # the tips of crow's feet at the outer eye corners can look like moles
    # Search only below the eyes and where there is no hair. In the fringe on the forehead, moles and hair strands look the same
    ym=np.median(Y,0); yy=np.mgrid[0:N,0:N][0]; ok[yy<c.c[[145,374],1].max()+.10*U0]=0; ref=np.median(ym[ok>0]) if ok.any() else 1
    xx=np.mgrid[0:N,0:N][1]; ok[(np.abs(xx-c.c[4,0])<.3*U0)&(yy<c.c[[145,374],1].max()+.35*U0)]=0      # tips of the fringe are often on the nose bridge
    ok[cv2.dilate((ym<.62*ref).astype(np.uint8),el(8))>0]=0
    if (ok>0).sum()<500: return []
    sd=1.48*np.median(np.abs(d[ok>0]-np.median(d[ok>0]))); th=max(.033,5*sd); f=G(ym/max(ref,1),2.2); fx,fy=cv2.Sobel(f,5,1,0,ksize=3),cv2.Sobel(f,5,0,1,ksize=3)
    H=[cv2.Sobel(fx,5,1,0,ksize=3),cv2.Sobel(fx,5,0,1,ksize=3),cv2.Sobel(fy,5,0,1,ksize=3)]
    n,lab,st,ce=cv2.connectedComponentsWithStats(((d>.5*th)&(ok>0)).astype(np.uint8)); O=[]
    for j in range(1,n):
        x,y,w,h,a=st[j]; dj=np.where(lab==j,d,0); pk=float(dj.max()); py,px=np.unravel_index(dj.argmax(),d.shape)
        if pk<th or a<5 or a>200 or max(w,h)>17: continue
        l1,l0=(lambda e:(e[0],e[1]))(np.linalg.eigvalsh([[H[0][py,px],H[1][py,px]],[H[1][py,px],H[2][py,px]]]))
        if l1<=0 or l0/l1>2.3: continue            # curvature very different in the two directions = a line, not a mole
        O.append((pk,np.float64([px,py]),max(w,h)/2/U0))
    return O
