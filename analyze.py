"""Per-frame analysis: YuNet face box, then a face crop, then 478 MediaPipe landmarks, expression and head angle, then MediaPipe segmentation (hair, hands, clothes). This file only records. It makes no decisions."""
import os; os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL','3'); os.environ.setdefault('GLOG_minloglevel','3')
import cv2,numpy as np
from video import Stop
M=os.path.join(os.path.dirname(os.path.abspath(__file__)),'models')
SEG=256; _S={}
OVAL=[10,338,297,332,284,251,389,356,454,323,361,288,397,365,379,378,400,377,152,148,176,149,150,136,172,58,132,93,234,127,162,21,54,103,67,109]
FILES=('face_detection_yunet_2023mar.onnx','face_landmarker.task','selfie_multiclass_256x256.tflite','face_recognition_sface_2021dec.onnx')
def missing(): return [f for f in FILES if not os.path.isfile(os.path.join(M,f))]
def check():                # Without this check, worker processes restart forever when a model is missing. So the main process checks first.
    miss=missing()
    if miss: raise Stop('models_missing',f"Model files are missing: {', '.join(miss)}\nRun this first: .venv/bin/python download_models.py")
def init():
    cv2.setNumThreads(1)
    fd=os.dup(2); nul=os.open(os.devnull,os.O_WRONLY); os.dup2(nul,2)      # hide the log output of the model loaders
    from mediapipe.tasks.python import vision,BaseOptions
    import mediapipe as mp
    B=lambda f:BaseOptions(model_asset_path=os.path.join(M,f))
    _S['mp']=mp
    _S['lm']=vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(base_options=B('face_landmarker.task'),num_faces=1,output_face_blendshapes=True,output_facial_transformation_matrixes=True))
    _S['sg']=vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(base_options=B('selfie_multiclass_256x256.tflite'),output_confidence_masks=True))
    _S['yn']=cv2.FaceDetectorYN.create(os.path.join(M,'face_detection_yunet_2023mar.onnx'),'',(320,320),.55,.3,50)
    os.dup2(fd,2); os.close(fd); os.close(nul)
def _crop(im,cx,cy,s,n):
    z=n/s; A=np.float32([[z,0,-(cx-s/2)*z],[0,z,-(cy-s/2)*z]])
    return cv2.warpAffine(im,A,(n,n),flags=cv2.INTER_AREA if z<1 else cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE),A
def one(a):
    i,im=a; h,w=im.shape[:2]; mp=_S['mp']; img=lambda x:mp.Image(image_format=mp.ImageFormat.SRGB,data=np.ascontiguousarray(x[...,::-1]))
    z=min(1,960/max(h,w)); s=cv2.resize(im,None,fx=z,fy=z,interpolation=cv2.INTER_AREA); _S['yn'].setInputSize((s.shape[1],s.shape[0])); _,d=_S['yn'].detect(s)
    th=cv2.resize(im,(48,48),interpolation=cv2.INTER_AREA); R=[]
    for q in(d if d is not None else []):
        x,y,bw,bh=q[:4]/z; sc=float(q[14])
        if bw<24: R.append(dict(box=np.float32([x,y,x+bw,y+bh]),score=sc,p=None,why='face too small')); continue
        c,A=_crop(im,x+bw/2,y+bh/2-.05*bh,1.8*max(bw,bh),640); r=_S['lm'].detect(img(c)); f=dict(box=np.float32([x,y,x+bw,y+bh]),score=sc,p=None,why='no landmarks found')
        if r.face_landmarks:
            p=(np.float32([[t.x,t.y] for t in r.face_landmarks[0]])*640-A[:,2])/A[0,0]
            T=r.facial_transformation_matrixes[0][:3,:3]; T=T/np.linalg.norm(T,axis=0)
            b={k.category_name:k.score for k in r.face_blendshapes[0]}; m=lambda k:(b[k+'Left']+b[k+'Right'])/2
            f.update(p=p,why='',yaw=float(np.degrees(np.arctan2(T[0,2],T[2,2]))),pitch=float(np.degrees(np.arcsin(np.clip(-T[1,2],-1,1)))),
                blink=m('eyeBlink'),look=m('eyeLookDown'),smile=m('mouthSmile'),squint=m('eyeSquint'))
            a0,a1=p.min(0),p.max(0); s=1.7*float((a1-a0).max()); cx,cy=(a0+a1)/2; c,A=_crop(im,cx,cy,s,SEG)
            C=_S['sg'].segment(img(c)).confidence_masks; C=np.stack([k.numpy_view().reshape(SEG,SEG) for k in C],2)
            f.update(seg=(C[...,[1,2,3]]*255).astype(np.uint8),cloth=(np.maximum(C[...,4],C[...,5])*255).astype(np.uint8),A=A)
            q=(p@A[:,:2].T+A[:,2]).astype(np.float32); hull=cv2.fillPoly(np.zeros((SEG,SEG),np.uint8),[np.int32(q[OVAL])],1)>0
            f['skin']=float(C[...,3][hull].mean()); f['hand']=float((C[...,2][hull]>.5).mean())
            # sharpness: detail energy around the eyes, nose and mouth, normalized by face size
            c,A=_crop(im,cx,cy,1.05*float((a1-a0).max()),200); g=cv2.cvtColor(c,6).astype(np.float32); g=cv2.GaussianBlur(g,(0,0),1); f['sharp']=float(cv2.Laplacian(g,5)[30:170,40:160].std()/max(g[30:170,40:160].std(),1))
            hsv=cv2.cvtColor(c,40)[60:150,50:150].reshape(-1,3); f['sat']=float(np.median(hsv[:,1]))
        R.append(f)
    return i,th,R
