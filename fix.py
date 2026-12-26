"""Retouch one frame: replace the crease areas with the smooth shading of the cheek around them, then add fine texture. The strength follows the expression and head pitch of each frame."""
import cv2,numpy as np
from track import EYE,el
from analyze import SEG
W3=np.float32([.114,.587,.299])
EL=[33,7,163,144,145,153,154,155,133,173,157,158,159,160,161,246]; ER=[263,249,390,373,374,380,381,382,362,398,384,385,386,387,388,466]
BL=[70,63,105,66,107,55,65,52,53,46]; BR=[300,293,334,296,336,285,295,282,283,276]
LIPS=[61,146,91,181,84,17,314,405,321,375,291,409,270,269,267,0,37,39,40,185]
NOSE=[5,51,281,64,294,48,278,98,327,97,326,2,129,358]; NOSTRIL=[64,98,97,2,326,327,294,1]
JAW=[139,127,234,93,132,58,172,136,150,149,176,148,152,377,400,378,379,365,397,288,361,323,454,356,368]
# The three levels. KF: strength in the crease areas. KE: strength below the eyes (calm, big smile). T: how much of the original pores to keep (0 = fine grain only). VOL: how much of the cheek shading to keep (sheen)
# EV: even the skin tone of the full face (flattens highlights, off by default). UN: brighten below the eyes. HI: brighten cheek highlights. LID: short lines below the lashes when the eyes are closed. MO: keep moles
LEVEL=dict(light=dict(KF=.72,KE=(.45,.62),T=1.,VOL=.7,EV=0.,UN=0.,HI=0.,LID=0.,MO=1.),
    medium=dict(KF=.90,KE=(.72,.90),T=.5,VOL=.7,EV=0.,UN=.025,HI=.012,LID=.7,MO=1.),
    heavy=dict(KF=1.,KE=(.85,1.),T=0.,VOL=.7,EV=0.,UN=.045,HI=.018,LID=1.,MO=1.))
SH,SW=8.,.022       # bright patches: threshold (brightness levels) and minimum radius (relative to the eye distance)
HL,FL,FM=.2,1.,.8          # highlight factor for a big smile or an already strong highlight; strength of the highlight floor
_n=np.random.default_rng(7).normal(size=(1024,1024)).astype(np.float32); NOISE=cv2.GaussianBlur(_n,(0,0),1.3)-cv2.GaussianBlur(_n,(0,0),3.5); NOISE/=NOISE.std()
def work(im,g,lv,moles=(),dbg=False):
    L=LEVEL[lv]; p=g['p']; lash,tilt,sm_=g['lash'],g['tilt'],g['smile']; mix=lambda a,b,t:a+(b-a)*t
    eL,eR=EYE(p); u=float(np.linalg.norm(eR-eL)); hi=p[:468]
    x0,y0=np.maximum(np.floor(hi.min(0)-.35*u),0).astype(int); x1,y1=np.ceil(hi.max(0)+.35*u).astype(int); x1=min(x1,im.shape[1]); y1=min(y1,im.shape[0])
    if x1-x0<20 or y1-y0<20: return (im,im) if dbg else im
    Z=float(np.clip(330/u,1,2)); src=im[y0:y1,x0:x1]; w,h=int(round((x1-x0)*Z)),int(round((y1-y0)*Z)); c=(cv2.resize(src,(w,h),interpolation=cv2.INTER_CUBIC) if Z>1 else src).astype(np.float32)
    P=((p-[x0,y0])*Z).astype(np.float32); u*=Z; ex=(P[263]+P[362]-P[33]-P[133]); ex=ex/np.linalg.norm(ex); ey=np.array([-ex[1],ex[0]])
    poly=lambda q:cv2.fillPoly(np.zeros((h,w),np.uint8),[np.int32(np.round(q))],1); hull=lambda q:poly(cv2.convexHull(np.float32(q))[:,0])
    G=lambda a,s:cv2.GaussianBlur(a,(0,0),max(s*u,.3))
    def GB(a,s):
        k=max(1,int(s*u/4)); q=cv2.resize(a,(max(1,w//k),max(1,h//k)),interpolation=cv2.INTER_AREA); return cv2.resize(cv2.GaussianBlur(q,(0,0),s*u/k),(w,h),interpolation=cv2.INTER_CUBIC)
    # --- masks
    up=P[[139,368]]-ey*.55*u; face=cv2.erode(poly(np.vstack([P[JAW],up[1:],up[:1]])),el((.03+.045*tilt)*u))
    lips=cv2.dilate(hull(P[LIPS]),el(.045*u)); nose=cv2.dilate(hull(P[NOSE]),el(.03*u))
    eyes=np.zeros((h,w),np.uint8); brow=eyes.copy()
    guard,closed=g['guard'],g['closed']; shut=[closed,closed]
    for a,cl in zip((EL,ER),shut):                 # Open eyes: protect the fullness below the eye. Smiling, narrowed eyes: release it. Head down: protect the lashes. Closed eyes: move the lower edge up so that the short lines below the lashes can be retouched
        k=sm_*(1-max(guard,closed)); ext=mix(.035,.012,k)*(1-.6*cl*(L['LID']>0))+.13*guard*mix(.55,1,tilt); rad=mix(.06,.045,k)-.022*cl*(L['LID']>0)
        eyes|=cv2.dilate(hull(np.vstack([P[a],P[a]+ey*ext*u])),el(rad*u))
    for s,o_ in((-1,33),(1,263)): cv2.circle(eyes,tuple(int(t) for t in P[o_]+s*ex*.05*u-ey*.01*u),int(.075*u),1,-1)      # The outer eye corner touches the hair and the mask can flicker there, so always protect it
    for a in(BL,BR): brow|=cv2.dilate(hull(P[a]),el(.05*u))
    fold=np.zeros((h,w),np.uint8); eye=fold.copy()
    for s,al,co in((-1,64,61),(1,294,291)):
        q=lambda b,o,d:P[b]+s*o*u*ex+d*u*ey
        fold|=poly([q(al,.02,-.16),q(al,.42,-.12),q(co,.65-.17*tilt,-.25),q(co,.65-.27*tilt,.35-.10*tilt),q(co,.25-.05*tilt,.60-.12*tilt),q(co,-.12,.42),q(co,.02,.05),q(co,-.08,-.10),q(al,.02,.10)])
    for s,inn,out,mid in((-1,133,33,145),(1,362,263,374)):
        q=lambda b,o,d:P[b]+s*o*u*ex+d*u*ey
        eye|=poly([q(inn,-.04,.04),q(inn,-.04,.24),q(mid,0,.40),q(out,.18,.38),q(out,.36,.15),q(out,.32,-.10),q(out,.03,-.05),q(mid,0,0)])
    A=g['A']; M=np.float32([[A[0,0]/Z,0,A[0,0]*x0+A[0,2]],[0,A[1,1]/Z,A[1,1]*y0+A[1,2]]]); sg=cv2.warpAffine(g['seg'],M,(w,h),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_REPLICATE).astype(np.float32)/255
    occ=cv2.dilate(((np.maximum(sg[...,1],sg[...,3])>.45)|(sg[...,0]>.75)).astype(np.uint8),el(.03*u))     # hands, clothes, scarf, large areas of hair
    b=G(c,.004); Y=b@W3; ck=(fold>0)&(lips==0)&(nose==0)&(face>0)&(occ==0); ref=float(np.median(Y[ck])) if ck.sum()>50 else 150.
    hsv=(b[...,2]-b[...,0])/np.maximum(Y,1); rh=float(np.median(hsv[ck])) if ck.sum()>50 else .4; h0,h1=min(.10,.25*rh),min(.18,.45*rh)      # lower the skin color threshold for cool light and fair skin
    def sk(lo): return np.clip((Y/max(ref,1)-lo)/.12,0,1)*(np.clip((hsv-h0)/max(h1-h0,.01),0,1) if rh>.06 else 1)
    hair=cv2.morphologyEx((sk(.50)<.5).astype(np.uint8),cv2.MORPH_OPEN,el(.012*u))
    lat=np.zeros((h,w),np.uint8)
    for s,o_ in((-1,33),(1,263)): q=lambda o,d:P[o_]+s*o*u*ex+d*u*ey; lat|=poly([q(.12,-.4),q(.9,-.4),q(.9,.42),q(.22,.42)])
    hair[(lat>0)&(sk(.66)<.5)]=1; hair[(eye>0)&(lat==0)&(sk(.22+.3*max(tilt,.5*lash))>.5)]=0; hair[(fold>0)&(sk(.16+.16*tilt)>.5)]=0
    sm=face*(1-lips)*(1-nose)*(1-eyes)*(1-brow)*(1-cv2.dilate(hair,el(.02*u)))*(1-occ); smf=sm.astype(np.float32)
    if sm.sum()<.15*u*u: return (im,im) if dbg else im
    # --- 1. Smooth base: leave out dark lines and bright edges, fill from the skin around them
    lo=G(c,.008); sc=ref/160                        # the threshold follows the face brightness, so dark scenes are not retouched too much
    def base(s,tol,n=3):
        wt=smf.copy()
        for k in range(n+1):
            B=GB(c*wt[...,None],s)/np.maximum(GB(wt,s),1e-3)[...,None]
            if k<n: wt=smf*np.exp(-((lo-B)@W3/(tol*max(sc,.4)))**2)+1e-3*smf
        return B
    Lf=base(.085,9); Le=base(.065,7)
    # --- 2. Fine texture: mix the original pores (without deep thin lines) and fine grain, by level
    hp=(c-G(c,.018))@W3; yy,xx=np.mgrid[0:h,0:w].astype(np.float32); S=[]
    for s,mid,al in((-1,145,64),(1,374,294)):
        q=(P[mid]+P[al])/2+s*.18*u*ex; r=int(.12*u); x,y=int(q[0]),int(q[1]); t=hp[max(0,y-r):max(0,y+r),max(0,x-r):max(0,x+r)]
        if t.size: S.append(1.48*np.median(np.abs(t-np.median(t))))
    sd=float(np.mean(S)) if S else 1.; amp=float(np.clip(sd,.5,1.3)); dx,dy=xx-P[4][0],yy-P[4][1]; a=(dx*ex[0]+dy*ex[1])/u*160+512; d=(dx*ey[0]+dy*ey[1])/u*160+512
    tex=(cv2.remap(NOISE,a.astype(np.float32),d.astype(np.float32),1,borderMode=4)*amp)[...,None]
    if L['T']>0: hf=c-G(c,.018); lim=2.2*max(sd,.5); hf=np.clip(hf,-lim,1.6*lim); tex=tex*(1-L['T'])+hf*L['T']
    soft=G(cv2.erode(sm,el(.012*u)).astype(np.float32),.014)
    mf=G((fold*face).astype(np.float32),.05)*soft; me=G((eye*face*(1-fold)).astype(np.float32),.03)*soft; vol=np.minimum(GB((c-Lf)*smf[...,None],.06),2)*L['VOL']
    m1=G(cv2.erode(sm,el(.015*u)).astype(np.float32),.02)
    fl=G(c,.009)@W3; CH=[]
    for md,s in((145,-1),(374,1)):
        q=P[md]+ey*.45*u+s*ex*.1*u; dx,dy=xx-q[0],yy-q[1]; a=(dx*ex[0]+dy*ex[1])/(.30*u); d=(dx*ey[0]+dy*ey[1])/(.22*u); e=a*a+d*d; ok=(e<1)&(m1>.5)
        if ok.sum()>50: CH.append((ok,(e<1)&(fl>.7*np.median(fl[ok])),np.exp(-np.maximum(e-.6,0)*1.5).astype(np.float32)*m1))
    def spot(ok,fall,v=None): yl=GB((o if v is None else v)@W3,.035); md_=np.median(yl[ok]); return np.clip((yl/md_-1.02)/.08,0,1)*fall,float(np.percentile(yl[ok],95)/md_-1)
    flat=c+(Lf-c)*np.clip(G((fold+eye).clip(0,1).astype(np.float32),.02),0,1)[...,None]      # remove the creases before this test, so that bright crease edges do not count as sunlight
    sun=max([float(np.clip((spot(ok,fall,flat)[1]-.105)/.03,0,1)) for ok,_,fall in CH],default=0)      # direct sunlight on one cheek
    # Keep large bright patches (sunlight, cheek highlights). They must be much brighter than the smooth base and wide enough. The thin bright edges beside creases are too narrow, and the morphological opening removes them
    def shine(B):
        d=np.maximum((lo-B)@W3-SH*sc,0)*smf; d=G(cv2.morphologyEx(d.astype(np.float32),cv2.MORPH_OPEN,el(SW*u)),.012)*sun; return B*(1+d/np.maximum(B@W3,20))[...,None]
    Lf=shine(Lf); Le=shine(Le)
    o=c.copy(); ke=mix(*L['KE'],sm_)
    o+=(Le+tex-o)*(ke*me)[...,None]; o+=(Lf+vol+tex-o)*(L['KF']*mf)[...,None]
    # --- 3. Even the skin tone, brighten below the eyes, soft highlights
    if L['EV']>0: mid=GB(o*smf[...,None],.06)/np.maximum(GB(smf,.06),1e-3)[...,None]; o+=(mid-G(o,.012))*(L['EV']*m1)[...,None]
    if L['UN']>0:
        und=np.zeros((h,w),np.float32)
        for md in(145,374): q=P[md]+ey*.17*u; dx,dy=xx-q[0],yy-q[1]; a=(dx*ex[0]+dy*ex[1])/(.26*u); d=(dx*ey[0]+dy*ey[1])/(.10*u); und=np.maximum(und,np.exp(-(a*a+d*d)/1.2).astype(np.float32))
        o*=1+(L['UN']*und*m1)[...,None]
    # Highlights: the reference is the median of the same cheek (the mouth side is darker and would make the full face look pale)
    H=[spot(ok,fall) for ok,_,fall in CH]
    for hi,own in H: o*=1+(L['HI']*mix(1,HL,max(sm_,float(np.clip((own-.066)/.014,0,1)))*(1-tilt))*hi)[...,None]      # brighten only what is already bright. Do less in a big smile or when this side already has a strong highlight, or a light spot appears below the eye
    # Floor: highlights must not be weaker than in the original. In a big smile the bright edges are mostly crease edges, so do not restore them, except in direct sunlight
    for ok,al,fall in CH:
        rg=lambda v:float(np.percentile(v[al],99)-np.median(v[al]))
        for _ in range(3):
            need=(rg(fl)+FM*(.7+1.4*sm_)*(1+sun)*(1-tilt)-rg(G(o,.009)@W3))*max(1-sm_**2,sun)*FL
            if need<=.1: break
            o*=1+(min(1.3*need/max(float(np.percentile(fl[al],99)),30),.05)*spot(ok,fall)[0])[...,None]
    if L['LID']>0 and max(shut)>0:                 # Short lines below the lashes when the eyes are closed: fill only thin dark lines along the eye direction. Do not change the vertical lashes
        ls=np.zeros((h,w),np.float32)
        for a,cl in zip((EL,ER),shut):
            sh=lambda t:hull(np.vstack([P[a],P[a]+ey*t*u])).astype(np.float32); ls=np.maximum(ls,np.clip(sh(.24)-sh(.06),0,1)*cl)
        def line(v,n): n=max(3,int(n*u)|1); K=np.zeros((n,n),np.uint8); m=n//2; cv2.line(K,tuple(np.int32(np.round(m-v*m))),tuple(np.int32(np.round(m+v*m))),1,1); return K
        Yo=(G(o,.003)@W3).astype(np.float32); f=cv2.morphologyEx(Yo,cv2.MORPH_CLOSE,line(ey,.07))-Yo; f=G(cv2.morphologyEx(f,cv2.MORPH_OPEN,line(ex,.035)),.004)*G(ls,.012)*L['LID']*(1-occ); o*=1+(f/np.maximum(Yo,20))[...,None]
    # --- 4. Put the moles back: take only the part of the mole that is darker than its surroundings, and put it on the retouched skin
    mm0=np.zeros((h,w),np.float32)
    for v,wt,r,_ in moles:
        q=(P[v]*wt[:,None]).sum(0); k=int(.045*u); X0,Y0=int(q[0])-2*k,int(q[1])-2*k      # landmarks can be slightly off, so align to the darkest small point nearby
        if X0<0 or Y0<0 or X0+4*k+1>w or Y0+4*k+1>h: continue
        t=Y[Y0:Y0+4*k+1,X0:X0+4*k+1]; t=(cv2.GaussianBlur(t,(0,0),max(.035*u,1))-cv2.GaussianBlur(t,(0,0),max(.008*u,.5)))[k:-k,k:-k]; ys,xs=np.mgrid[-k:k+1,-k:k+1]; t=t[:2*k+1,:2*k+1]*np.exp(-(xs**2+ys**2)/(1.2*k*k))
        j=np.unravel_index(t.argmax(),t.shape); q=q+[xs[j],ys[j]]; R=max((r+.022)*u,2); t=int(3*R)+2; X0,Y0=int(q[0])-t,int(q[1])-t; X1,Y1=X0+2*t+1,Y0+2*t+1
        if X0<0 or Y0<0 or X1>w or Y1>h or not sm[int(q[1]),int(q[0])]: continue
        ys,xs=np.mgrid[Y0:Y1,X0:X1]; D=np.hypot(xs-q[0],ys-q[1]); m=np.clip((1.45*R-D)/(.45*R),0,1).astype(np.float32)[...,None]*L['MO']
        ring=(D>1.3*R)&(D<2.3*R)&(sm[Y0:Y1,X0:X1]>0)
        if ring.sum()<8: continue
        cp,op=c[Y0:Y1,X0:X1],o[Y0:Y1,X0:X1]; dk=np.minimum(cp-np.median(cp[ring],0),0); o[Y0:Y1,X0:X1]=op*(1-m)+np.minimum(np.median(op[ring],0)+dk,op+2)*m; mm0[Y0:Y1,X0:X1]=np.maximum(mm0[Y0:Y1,X0:X1],m[...,0])
    dn=(lambda a:cv2.resize(a,(x1-x0,y1-y0),interpolation=cv2.INTER_AREA)) if Z>1 else (lambda a:a)
    m=np.maximum.reduce([dn(mf),dn(me),dn(mm0)])[...,None] if Z>1 else 1.; m=m if lv!='light' else 0.      # Resizing loses fine detail: use the result directly in the crease areas, and add the difference elsewhere
    D=dn(o-c)*(1-m)+((dn(o)-src)*m if Z>1 else dn(o-c)*m)
    r=im.astype(np.float32); r[y0:y1,x0:x1]+=D*g['k']; r=np.clip(r+.5,0,255).astype(np.uint8)
    if dbg:
        t=dn(np.dstack([me,m1*.45+mm0,mf])); q=im.copy(); q[y0:y1,x0:x1]=np.clip(q[y0:y1,x0:x1]*.6+t*110,0,255)
        for i in(OV:=EL+ER+LIPS+BL+BR+NOSE+JAW): cv2.circle(q,tuple(int(v) for v in p[i]),1,(0,255,255),-1)
        return r,q
    return r
