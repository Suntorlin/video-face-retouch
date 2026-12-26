"""Clean the skin in one AI-generated portrait image. The tool removes the "dirty" look and keeps the face.

prepare(im,denoise=True) -> (image, info)   film grain, noise and JPEG blocks: measure them and, if they are strong, remove them from the full image
clean(im,g) -> image         im: BGR uint8. g: one face from track.segments() (it uses the keys p, seg, A and k)
find_moles(im,g) -> list     moles in one image: [(x, y, radius, contrast)] in pixels

How to use them:
  im2,info=prepare(im)       # denoise=False is the off switch. If the image is not grainy, im2 is im (the same object)
  g=...                      # analyze im2, not im: strong grain lowers the score of the face detector, and then a real face is skipped
  out=clean(im2,g)           # no face found: keep im, not im2
info: grain (strength in 8-bit levels), jpeg (block edges compared with the pixels between them, 1 = no blocks), denoised (True or False)

clean() splits the skin into layers with edge-preserving filters, then changes each layer by a different amount:
  texture   hard relief, fingerprint-like rings, coarse pores: lower the contrast only where it is above a normal level
  middle    blotches and hard lines: reduce
  low       dull patches and dark areas below the eyes: reduce, dark parts more than bright parts
  color     red, yellow and gray patches: pull to the skin color that is normal for the same brightness on this face
  shine     oily highlights: compress only the part above a limit, and give the skin color back
It adds no noise. It does not change the mean brightness of the face. Pixels outside the face stay the same (prepare() changes the full image, so that the face and the background match)."""
from concurrent.futures import ThreadPoolExecutor
import os,cv2,numpy as np
from scipy.fft import dctn,idctn          # not matmul: its own threads and the threads of prepare() would block each other
from track import EYE,el
from analyze import OVAL
from fix import EL,ER,BL,BR,LIPS,NOSTRIL
# TEX, PORE: normal contrast (L* units) of the coarse relief and of the fine pores. Skin below this level does not change
# MID: how much of the blotches to remove. LOW: the same for large dull patches (dark side, bright side). EYE: how much of the darkness below the eyes to remove
# TONE: how much of the color patches to remove. SHINE: where highlight compression starts (L* above the skin around it) and how much of the rest to keep
SET=dict(TEX=.32,PORE=.55,MID=.62,LOW=(.32,.10),EYE=.6,TONE=.55,SHINE=(5.,.55))
# GRAIN: prepare() starts at this grain strength. JPEG: and at this strength of the block edges (about quality 75 and lower). Below both limits it does nothing
# CUT: a detail must be this many times stronger than the grain to stay (brightness, color). WIENER: how strong the second step is (the same order)
# TEXTURE: in hair and cloth, lower the noise level by up to this part, because weak strands are not stronger than the grain. SPOT: a small dark spot (mole) this many times stronger than the grain comes back
# SMOOTH: grain strength where the extra step for large soft blotches starts, and where it is full. KEEP: grain strength that stays, the same on the full image. A clean AI image has 0.6 to 1.2. With 0 the skin looks like plastic
# BLOCK: noise level for one unit of JPEG block edge (brightness, color)
PRE=dict(GRAIN=2.5,JPEG=2.1,CUT=(3.,4.),WIENER=(1.,2.),TEXTURE=.45,SPOT=4.7,SMOOTH=(4.,7.),KEEP=.8,BLOCK=(2.,5.))
ramp=lambda x,a,b:np.clip((x-a)/(b-a),0,1)

# --- grain. The grain is on the full image and it has the same spectrum everywhere. So: learn the spectrum in the flattest blocks, then remove from each block only what is not stronger than it
OPP=np.float32([[1/3**.5]*3,[1/2**.5,0,-1/2**.5],[1/6**.5,-2/6**.5,1/6**.5]])       # BGR -> brightness and two colors (a rotation, so the noise level stays the same)
def _split(y,n): h,w=y.shape[:2]; return y.reshape(h//n,n,w//n,n,3).transpose(0,2,4,1,3)      # image -> blocks (row, column, channel, n, n)
def _blocks(im,n,o=(0,0)):  # DCT energy and mean brightness of the blocks that are not black or white
    im=im[o[0]:,o[1]:]; h,w=[v//n*n for v in im.shape[:2]]; im=im[:h,:w].astype(np.float32); B=_split(im@OPP.T,n).reshape(-1,3,n,n); R=_split(im,n).reshape(len(B),-1)
    ok=((R<3)|(R>252)).mean(1)<.02; B=B[ok]; return dctn(B,axes=(2,3),norm='ortho')**2,B[:,0].mean((1,2))/3**.5
def _grid(im):              # JPEG blocks: the step at every 8th pixel compared with the pixels between them, in smooth places. Returns (ratio, step, first row, first column)
    y=im.astype(np.float32).mean(2); O=[]
    for a in(y.T,y):
        d=np.abs(np.diff(a,axis=1)); n=d.shape[1]//8
        if n<4 or len(d)<32: return 1.,0.,0,0
        s=d[:,:n*8].reshape(len(d),n,8); q=(s.sum(2)-s.max(2))/7<2.5
        if q.sum()<200: return 1.,0.,0,0
        c=np.minimum(s[q],12).mean(0); j=int(c.argmax()); m=float(np.median(c)); O.append((float(c[j])/max(m,.05),float(c[j])-m,(j+1)%8))
    return min(O[0][0],O[1][0]),max(O[0][1],O[1][1]),O[0][2],O[1][2]
def _level(im,pc):          # grain strength in the flattest places of the image. A face or a wall is flat, hair and clothes are not
    E,_=_blocks(im,8)
    if len(E)<60: return 0.
    i,j=np.mgrid[:8,:8]; k=(i+j>=3)&(i+j<6); e=E[:,:,k].mean(2); return float(max(np.percentile(np.sqrt(e[:,0]),pc)/3**.5,np.percentile(np.sqrt((e[:,1]+e[:,2])/2),pc)))
def _model(im,n,pc,o,add):  # spectrum of the grain, and its strength for each brightness (film has less grain in white parts)
    E,m=_blocks(im,n,o)
    if len(E)<20: return None
    i,j=np.mgrid[:n,:n]; k=(i+j>=3*n//8)&(i+j<9*n//8); e=np.sqrt(E[:,0][:,k].mean(1)); lim=float(np.percentile(e,pc)); q=e<=lim; P=[]
    for c in range(3):      # the lowest frequencies hold the shading of the picture, so use the level of the next ones there
        p=np.median(E[q,c],0)/.455; lo=i+j<n//4; p[lo]=np.median(p[(~lo)&(i+j<7*n//16)]); P.append(cv2.GaussianBlur(p.astype(np.float32),(0,0),.7)+add[c>0]**2)
    x,s=[127.],[1.]
    for a in range(0,256,32):
        t=(m>=a)&(m<a+32)
        if t.sum()>=60: x.append(a+16.); s.append(float(np.percentile(e[t],pc))/max(lim,1e-3))
    x,s=(x[1:],s[1:]) if len(x)>1 else (x,s); return np.stack(P),x,np.clip(s,0,1.1)
def _texture(y,sc):         # 0-1: areas full of fine texture (hair, cloth). One edge or one eye is not such an area, so take the median of the blocks nearby. Weak hair is visible here also when no single strand is
    h,w=[v//8 for v in y.shape]; d=y-cv2.GaussianBlur(y,(0,0),1.5); q=lambda a:cv2.resize(a,(w,h),interpolation=cv2.INTER_AREA).astype(np.float32); e=np.log(q(d*d)+1e-3)-2*np.log(q(sc)+1e-3)
    m=q(y); ok=(m>20)&(m<235); e=cv2.medianBlur(e,5); e=np.exp(e-(np.percentile(e[ok],15) if ok.sum()>50 else np.median(e)))-1; return cv2.resize(cv2.GaussianBlur((ramp(e,.3,1.)*ramp(m,8,20)).astype(np.float32),(0,0),1),(y.shape[1],y.shape[0]),interpolation=cv2.INTER_LINEAR)
def _spots(x,d,sc,flat,lim):     # small dark spots in what the filter removed. Grain has no spot that is as strong at the size of a mole
    r=(x-d)@OPP.T; out=np.zeros_like(r); y=x.mean(2); flat=flat&(cv2.GaussianBlur(y,(0,0),4)>40)&(cv2.GaussianBlur(y,(0,0),4)<235)
    if flat.sum()<5000: return out
    w=cv2.GaussianBlur(flat.astype(np.float32),(0,0),25)+1e-3         # the grain is not equally strong everywhere, so compare a spot with the area around it
    for z in(1.6,2.4,3.6):
        b=cv2.GaussianBlur(r[...,0],(0,0),z)/np.maximum(sc,.2); s=max(1.48*float(np.median(np.abs(b[flat]))),1e-3); loc=np.sqrt(cv2.GaussianBlur(np.where(flat,np.minimum(b*b,16*s*s),0).astype(np.float32),(0,0),25)/w); t=-b/np.maximum(s,loc); m=cv2.dilate(((t>lim)&flat).astype(np.uint8),el(1.5*z))
        if m.any(): m=cv2.GaussianBlur(m.astype(np.float32),(0,0),z*.6)[...,None]; b=cv2.GaussianBlur(r,(0,0),z*.4)*m; out=np.where(np.abs(b)>np.abs(out),b,out)
    return out@OPP
def _shrink(y,P,sc,n,step,pilot=None):      # overlapping blocks. Without a pilot: keep the strong coefficients only. With a pilot (first result): scale each coefficient by its signal part
    h,w=y.shape[:2]; H,W=[(v+n-1)//n*n+n for v in(h,w)]; O=np.zeros((3,H+n,W+n),np.float32); Z=O.copy(); pad=lambda a:cv2.copyMakeBorder(a,n,H-h,n,W-w,cv2.BORDER_REFLECT_101)
    chan=lambda a:np.ascontiguousarray(pad(a).transpose(2,0,1)); shape=(3,H//n,n,W//n,n); P=P[:,None,:,None,:]; win=np.outer(*[np.kaiser(n,2.).astype(np.float32)]*2)[None,None,:,None,:]
    fwd=lambda a:dctn(a.reshape(shape),axes=(2,4),norm='ortho'); inv=lambda a:idctn(a,axes=(2,4),norm='ortho'); Y=chan(y); S=pad(sc); G=None if pilot is None else chan(pilot)
    for a in range(0,n,step):
        for b in range(0,n,step):
            s=np.s_[:,a:a+H,b:b+W]; F=fwd(Y[s]); v=S[s[1:]][n//2::n,n//2::n][None,:,None,:,None]**2*P
            if G is None: g=(F*F>v).astype(np.float32)
            else: q=fwd(G[s]); q*=q; g=q/(q+v)
            g[:,:,0,:,0]=1; k=win/np.maximum((g*g).sum((2,4),keepdims=True),1); O[s]+=(inv(F*g)*k).reshape(3,H,W); Z[s]+=np.broadcast_to(k,shape).reshape(3,H,W)
    return (O/np.maximum(Z,1e-9))[:,n:n+h,n:n+w].transpose(1,2,0)
def _denoise(im,S,pc,o,add,tex=True):              # im: float32 BGR. It runs in horizontal strips with a margin, so that the result does not depend on the strips and large images do not fill the memory
    A,B=_model(im,16,pc,o,add),_model(im,32,pc,o,add)
    if A is None or B is None: return im.copy()
    w=lambda k:np.float32([k[0],k[1],k[1]])[:,None,None]; PA,PB=A[0]*w(S['CUT'])**2,B[0]*w(S['WIENER']); out=np.empty_like(im); H=len(im)
    Y=im.mean(2); m=cv2.GaussianBlur(Y,(0,0),4); lev=lambda M:np.interp(m,M[1],M[2]).astype(np.float32); sa,sb=lev(A),lev(B); T=_texture(Y,sa) if tex else 0.; t=1-S['TEXTURE']*T; sp=sa; sa,sb=sa*t,sb*t
    def strip(t):
        a,b=max(t-64,0),min(t+256+64,H); y=im[a:b]@OPP.T
        r=_shrink(y,PB,sb[a:b],32,8,_shrink(y,PA,sa[a:b],16,4)); out[t:t+256]=(r@OPP)[t-a:t-a+256]
    with ThreadPoolExecutor(min(8,os.cpu_count() or 4)) as X: list(X.map(strip,range(0,H,256)))
    return out+_spots(im,out,sp,T<.3,S['SPOT']) if tex else out
def prepare(im,denoise=True,**kw):
    S={**PRE,**kw}; ratio,step,r0,c0=_grid(im); jp=ratio>=S['JPEG']; pc=20 if jp else 5     # JPEG makes the flattest blocks fully flat, so look at blocks with a little more detail
    lv=_level(im,pc); info=dict(grain=round(lv,2),jpeg=round(ratio,2),denoised=False)
    if not denoise or not(jp or lv>=S['GRAIN']) or min(im.shape[:2])<64: return im,info
    x=im.astype(np.float32); o=((r0+4)%8,(c0+4)%8) if jp else (0,0); add=[v*step if jp else 0. for v in S['BLOCK']]; pc=20 if jp else 8; d=_denoise(x,S,pc,o,add); k=float(ramp(lv,*S['SMOOTH']))
    if k>0:                 # large soft blotches: do the same on a half-size image, and use it in flat places only, so that hair, eyes, moles and cloth stay sharp
        h,w=im.shape[:2]; half=lambda a:cv2.resize(a,(w//2,h//2),interpolation=cv2.INTER_AREA); q=half(d); e=_denoise(half(x),S,8,(0,0),(0.,0.),False)-q
        y=q.mean(2); act=np.sqrt(cv2.GaussianBlur((y-cv2.GaussianBlur(y,(0,0),3))**2,(0,0),3)); e*=(k*(1-ramp(act,.35*lv,.9*lv)))[...,None].astype(np.float32); d+=cv2.resize(e,(w,h),interpolation=cv2.INTER_LINEAR)
    if lv>=S['GRAIN']: d+=(x-d)*min(S['KEEP']/lv,1.)
    info['denoised']=True; return np.clip(d+.5,0,255).astype(np.uint8),info

class _Face:                # crop, Lab image, masks. All sizes are relative to the eye distance u
    def __init__(s,im,g):
        p=g['p']; eL,eR=EYE(p); u=s.u=float(np.linalg.norm(eR-eL)); hi=p[:468]; H,W=im.shape[:2]
        x0,y0=np.maximum(np.floor(hi.min(0)-[.3*u,.6*u]),0).astype(int); x1,y1=np.ceil(hi.max(0)+.3*u).astype(int); s.x0,s.y0,s.x1,s.y1=x0,y0,min(x1,W),min(y1,H)
        s.src=im[s.y0:s.y1,s.x0:s.x1]; h,w=s.h,s.w=s.src.shape[:2]; P=s.P=(p-[x0,y0]).astype(np.float32)
        s.lab=cv2.cvtColor(s.src.astype(np.float32)/255,cv2.COLOR_BGR2Lab)
        ex=P[263]+P[362]-P[33]-P[133]; s.ex=ex=ex/np.linalg.norm(ex); s.ey=ey=np.array([-ex[1],ex[0]]); s.yy,s.xx=np.mgrid[0:h,0:w].astype(np.float32)
        A=g['A']; M=np.float32([[A[0,0],0,A[0,0]*x0+A[0,2]],[0,A[1,1],A[1,1]*y0+A[1,2]]]); s.seg=cv2.warpAffine(g['seg'],M,(w,h),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_REPLICATE).astype(np.float32)/255
        s._masks()
    def poly(s,q): return cv2.fillPoly(np.zeros((s.h,s.w),np.uint8),[np.int32(np.round(q))],1)
    def hull(s,q): return s.poly(cv2.convexHull(np.float32(q))[:,0])
    def blur(s,a,r):        # Gaussian blur, r relative to u. Large sizes run on a smaller image
        r=max(r*s.u,.3); k=max(1,int(r/5))
        if k==1: return cv2.GaussianBlur(a,(0,0),r)
        q=cv2.resize(a,(max(1,s.w//k),max(1,s.h//k)),interpolation=cv2.INTER_AREA); return cv2.resize(cv2.GaussianBlur(q,(0,0),r/k),(s.w,s.h),interpolation=cv2.INTER_LINEAR)
    def _masks(s):
        P,u,ey=s.P,s.u,s.ey; Y=cv2.GaussianBlur(s.lab[...,0],(0,0),max(.004*u,.4))
        oval=s.poly(P[OVAL])|s.poly(P[OVAL]-ey*.30*u)|s.poly(P[OVAL]-ey*.15*u); oval[(s.seg[...,2]<.5)]=0; oval=cv2.erode(cv2.morphologyEx(oval,cv2.MORPH_OPEN,el(.05*u)),el(.02*u))
        eyes=np.zeros((s.h,s.w),np.uint8)
        for a in(EL,ER): eyes|=cv2.dilate(s.hull(np.vstack([P[a],P[a]+ey*.02*u])),el(.055*u))
        for a in(BL,BR): eyes|=cv2.dilate(s.hull(P[a]),el(.045*u))
        feat=eyes|cv2.dilate(s.hull(P[LIPS]),el(.035*u))
        base=cv2.dilate(s.hull(np.vstack([P[NOSTRIL],P[[98,97,2,326,327]]+ey*.05*u])),el(.02*u)); feat|=base      # nostrils and the shadow below the nose
        # hair and objects in front of the skin: much darker or brighter than the skin near them, or long thin lines
        ok=(oval>0)&(feat==0); s.ref=ref=float(np.median(Y[ok])) if ok.sum()>50 else 60.; loc=s.fill(Y[...,None],ok&(Y>.6*ref),.12)[...,0]
        s.crs=s.crease(); dark=(Y<np.where(s.fold>0,.36,.62)*loc-2).astype(np.uint8); line=s.lines(Y,ok); hair=cv2.dilate(cv2.morphologyEx(dark,cv2.MORPH_OPEN,el(1)),el(.012*u))|cv2.dilate(line,el(max(.006*u,1)))
        s.strand=(line>0)&ok; s.oval=oval; s.hard=((oval>0)&(feat==0)&(hair==0)); s.skin=s.blur(cv2.erode(s.hard.astype(np.uint8),el(max(.006*u,1))).astype(np.float32),.010)*s.hard*(1-s.blur(cv2.dilate(base,el(.045*u)).astype(np.float32),.025))      # wide fade around the nose base, because its shadow has no clear edge
        s.far=cv2.distanceTransform(s.hard.astype(np.uint8),cv2.DIST_L2,5)/u      # distance to the nearest pixel that is not skin
        s.nose=s.blur(cv2.dilate(s.hull(P[[168,6,197,195,5,4,1,45,275,51,281]]),el(.04*u)).astype(np.float32),.04)
        s.edge=s.blur(cv2.erode(oval,el(.05*u)).astype(np.float32),.03)      # fade at the edge of the face, so that the neck and the ears show no seam
    def lines(s,Y,ok):      # long thin lines = loose hair. Skin relief is shorter and weaker
        if s.u>300:         # large image: search on a smaller copy
            z=300/s.u; u,s.u=s.u,300.; w,h=s.w,s.h; q=(max(1,int(w*z)),max(1,int(h*z))); s.w,s.h=q; c,s.crs=s.crs,cv2.resize(s.crs,q,interpolation=cv2.INTER_NEAREST)
            try: o=s.lines(cv2.resize(Y,q,interpolation=cv2.INTER_AREA),cv2.resize(ok.astype(np.uint8),q,interpolation=cv2.INTER_NEAREST)>0)
            finally: s.u,s.w,s.h,s.crs=u,w,h,c
            return cv2.resize(o,(w,h),interpolation=cv2.INTER_NEAREST)
        n=int(.20*s.u)|1; m=n//2; r=max(.008*s.u,1.5); O=np.zeros((s.h,s.w),np.uint8)
        for D in(cv2.morphologyEx(Y,cv2.MORPH_CLOSE,el(r))-Y,Y-cv2.morphologyEx(Y,cv2.MORPH_OPEN,el(r))):
            R=np.zeros_like(Y)
            for a in np.arange(0,180,7.5):
                K=np.zeros((n,n),np.uint8); v=m*np.array([np.cos(np.radians(a)),np.sin(np.radians(a))]); cv2.line(K,tuple(np.int32(np.round(m-v))),tuple(np.int32(np.round(m+v))),1,1); R=np.maximum(R,cv2.morphologyEx(D,cv2.MORPH_OPEN,K))
            t=max(1.6,4*float(np.median(R[ok])) if ok.any() else 0); q=((R>t)|((D>2*t)&(cv2.dilate((R>t).astype(np.uint8),el(.04*s.u))>0))).astype(np.uint8)
            j,lab,st,_=cv2.connectedComponentsWithStats(q,connectivity=8); own=np.bincount(lab.ravel(),s.crs.ravel(),j)/np.maximum(st[:,4],1)      # lines in the smile and eye areas are creases, not hair
            O|=((np.hypot(st[:,2],st[:,3])>.24*s.u)&(own<.5)&(np.arange(j)>0))[lab].astype(np.uint8)
        return O
    def crease(s):          # areas of the smile lines, the lines below the eyes and the crow's feet
        o=np.zeros((s.h,s.w),np.uint8); P,u=s.P,s.u; s.fold=cv2.dilate(s.hull(P[[133,362,61,291,168]]),el(.10*u))      # dark skin in s.fold is a shadow, not hair
        for k,al,co,inn,out in((-1,64,61,133,33),(1,294,291,362,263)):
            q=lambda b,x,y:P[b]+k*x*u*s.ex+y*u*s.ey
            s.fold|=s.poly([q(al,.0,-.16),q(al,.42,-.12),q(co,.60,-.25),q(co,.60,.35),q(co,.25,.60),q(co,-.12,.42),q(co,0,0)])
            s.fold|=s.poly([q(inn,-.06,.02),q(inn,-.04,.30),q(out,-.05,.36),q(out,-.05,.02)])
            o|=s.poly([q(inn,-.06,.02),q(inn,-.04,.30),q(out,.10,.45),q(out,.42,.30),q(out,.42,-.12),q(out,.03,-.05)])
        return o|s.fold
    def fill(s,a,ok,r=.05): # replace pixels that are not skin with the skin around them, so that hair and lips do not leak into the filters
        w=ok.astype(np.float32); o=None
        for k in(8,4,2,1):
            n=s.blur(w,r*k); v=s.blur(a*w[...,None],r*k); v=v.reshape(a.shape)/np.maximum(n,1e-4)[...,None]; c=ramp(n,.02,.2)[...,None]; o=v if o is None else o+(v-o)*c
        return a*w[...,None]+o*(1-w[...,None])
    def gf(s,a,r,eps):      # guided filter with itself as the guide: smooths variation below eps, keeps edges above it
        k=lambda x:s.blur(x,r); m=k(a); v=np.maximum(k(a*a)-m*m,0); q=v/(v+eps*eps); return k(q)*a+k(m*(1-q))
    def spot(s,c,a,b):      # soft ellipse at c, half axes a (along the eyes) and b
        dx,dy=s.xx-c[0],s.yy-c[1]; x=(dx*s.ex[0]+dy*s.ex[1])/(a*s.u); y=(dx*s.ey[0]+dy*s.ey[1])/(b*s.u); return np.exp(-(x*x+y*y)).astype(np.float32)

def _moles(f):              # A single image has no other frames for a check. So a mole must be small, round, clearly darker than the skin, and alone.
    # The last value is False for a dark point next to hair: it can be a mole or a hair tip. clean() keeps both kinds, find_moles() returns only the sure ones
    u=f.u; L=f.fill(f.lab,f.hard)[...,0]; y=f.blur(L,.004); R=f.blur(L,.05); d=(R-y)*f.hard; q=f.far>.05; sd=1.48*float(np.median(np.abs(d[q]-np.median(d[q])))) if q.any() else 1.
    th=float(np.clip(5*sd,3.2,8)); n,lab,st,ce=cv2.connectedComponentsWithStats((d>.45*th).astype(np.uint8),connectivity=8); C=[]
    bad=[(f.P[133],.30),(f.P[362],.30),(f.P[61],.20),(f.P[291],.20)]      # creases at the inner eye corners and shadows at the mouth corners look like moles
    for j in range(1,n):
        x,q,w,h,a=st[j]; r=np.sqrt(a/np.pi)/u
        if max(w,h)>.13*u or not .005<r<.05 or any(np.hypot(ce[j][0]-c[0],ce[j][1]-c[1])<k*u for c,k in bad): continue
        t=lab[q:q+h,x:x+w]==j; pk=float(d[q:q+h,x:x+w][t].max())
        if pk<.6*th: continue
        ys,xs=np.nonzero(t); e=np.linalg.eigvalsh(np.cov(np.vstack([xs,ys]))+np.eye(2)/12) if a>3 else np.ones(2); C.append((float(ce[j][0]),float(ce[j][1]),r*u,pk,float(np.sqrt(e[1]/max(e[0],1e-3)))))
    O=[]
    for x,q,r,pk,e in C:
        near=sum(1 for c in C if 0<np.hypot(c[0]-x,c[1]-q)<.22*u and c[3]>.6*pk)
        if pk>=th and e<1.8 and near<=2 and f.edge[int(q),int(x)]>.02: O.append((x,q,r,pk,bool(f.far[int(q),int(x)]>.05)))
    return sorted(O,key=lambda o:-o[3])[:12]
def find_moles(im,g): f=_Face(im,g); return [(x+f.x0,y+f.y0,r,c) for x,y,r,c,sure in _moles(f) if sure]

def clean(im,g,strength=1.,dbg=False,**kw):
    S={**SET,**kw}; f=_Face(im,g); u,P=f.u,f.P
    if f.hard.sum()<.3*u*u: return (im,None) if dbg else im
    lab=f.lab; F=f.fill(lab,f.hard); L=F[...,0]; ms=_moles(f)
    # moles: take them out before the filters, put them back at the end
    mole=np.zeros_like(L)
    for x,y,r,_,_ in ms: R=max(1.9*r,.012*u); mole=np.maximum(mole,ramp(-np.hypot(f.xx-x,f.yy-y),-1.5*R,-R).astype(np.float32))
    F=f.fill(F,f.hard&(mole<.02),.03); L=F[...,0]; gone=lab-F                 # gone: the moles alone (0 in other skin)
    # --- layers
    sd=float(np.median(f.blur(np.abs(L-f.blur(L,.02)),.05)[f.hard]))*1.25
    s1=f.gf(L,.024,float(np.clip(2.5*sd,2.,6.))); s2=f.gf(s1,.06,4.5); s3=f.gf(s2,.20,9.)
    t=L-s1; fine=t-f.blur(t,.0045); coarse=t-fine
    def calm(a,lim,lo):    # lower the contrast to lim where the local contrast is higher (but keep the part lo, for stubble and old skin), and clip single bright points
        e=np.sqrt(f.blur(a*a,.045)+1e-6); lim=np.maximum(lim,lo*e); a=a*np.minimum(1,lim/e); return np.where(a>0,2.2*lim*np.tanh(a/(2.2*lim)),3*lim*np.tanh(a/(3*lim)))
    mid=s1-s2; low=s2-s3
    nk=1-.7*f.nose                                                # the nose is all shape, so change its shading less
    o=s3+low*np.where(low<0,1-S['LOW'][0]*nk,1-S['LOW'][1]*nk)+mid*(1-S['MID']*(1-np.where(mid>0,.85,.35)*f.nose))+calm(coarse,S['TEX'],.4)+calm(fine,S['PORE'],.55)
    # --- dark areas below the eyes: lift a part of the difference to the cheek below
    lift=np.zeros_like(L); dab=np.zeros_like(F[...,1:]); Fb=f.blur(F,.03)
    for m,s in((145,-1),(374,1)):
        e=f.spot(P[m]+f.ey*.15*u,.24,.11); c=f.spot(P[m]+f.ey*.42*u,.20,.12)*f.hard; w=e*f.hard
        if w.sum()<.004*u*u or c.sum()<.004*u*u: continue
        ck=(Fb*c[...,None]).sum((0,1))/c.sum(); d=np.clip(ck-Fb,[0,-6,-6],[9,6,6]); lift+=d[...,0]*e*S['EYE']; dab+=d[...,1:]*(e*S['EYE'])[...,None]
    fr=ramp(f.far,0,.07)*ramp(f.far,0,.07); o+=f.blur((lift*fr).astype(np.float32),.015)
    # --- shine: compress what is clearly above the skin around it
    wide=f.fill(F,f.hard&(L<f.blur(L,.15)+S['SHINE'][0]),.12); wide=f.blur(wide,.12); k0,k1=S['SHINE']; ov=np.maximum(o-wide[...,0]-k0,0); cut=ov*(1-k1); cut*=1-.8*ramp(f.blur((ov>0).astype(np.float32),.12),.35,.75)      # a large bright area is light, not oil
    cut=cut*(1-.9*f.nose); o-=f.blur(cut.astype(np.float32),.006); sh=ramp(f.blur(ov.astype(np.float32),.01),0,8)*(1-.75*f.nose)
    # --- color: the normal color of this face for each brightness, then pull the patches to it
    ab=f.blur(F[...,1:],.012); lo=f.blur(F[...,1:],.05); x=(f.blur(L,.05)-f.ref)/20; X=np.dstack([np.ones_like(x),x,x*x]); q=f.hard&(f.edge>.5); w=np.ones(int(q.sum()),np.float32); A=X[q]; B=lo[q]
    for _ in range(4): W=(A*w[:,None]).T; K=np.linalg.solve(W@A+np.eye(3)*1e-3*len(w),W@B); r=np.linalg.norm(B-A@K,axis=1); w=1/(1+(r/3)**2)
    res=lo-X@K; keep=1-ramp(np.linalg.norm(res,axis=2),5,11)                   # very different color = colored light or make-up, so leave it
    rosy=ramp(res[...,0],0,3); pull=S['TONE']*keep*(1-.9*rosy)                  # blush is normal: reduce it less
    nab=ab-res*pull[...,None]+f.blur(dab.astype(np.float32),.02)*(1-pull)[...,None]; nab=nab+(wide[...,1:]-nab)*(.5*sh)[...,None]
    out=np.dstack([o,nab]).astype(np.float32)
    # --- the mean brightness and color of the face stay the same
    q=f.skin*f.edge; mean=((out-F)*q[...,None]).sum((0,1))/max(float(q.sum()),1.); out-=mean
    m=(f.skin*f.edge*strength*g.get('k',1.))[...,None]; D=(out+gone*mole[...,None]-lab)*m
    new=cv2.cvtColor((lab+D).astype(np.float32),cv2.COLOR_Lab2BGR)*255; old=cv2.cvtColor(lab,cv2.COLOR_Lab2BGR)*255
    r=im.copy(); z=f.src.astype(np.float32)+(new-old); a=m[...,0]>0; r[f.y0:f.y1,f.x0:f.x1][a]=np.clip(z[a]+.5,0,255).astype(np.uint8)
    if dbg: return r,dict(face=f,moles=ms,m=m[...,0],strand=f.strand,s1=s1,s2=s2,s3=s3,sd=sd)
    return r
