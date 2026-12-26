#!/usr/bin/env python
"""Download the 4 model files from their official locations and check the SHA-256 of each file. Python standard library only."""
import hashlib,os,sys,urllib.request
DIR=os.path.join(os.path.dirname(os.path.abspath(__file__)),'models')
MP='https://storage.googleapis.com/mediapipe-models/'
CV='https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/'
FILES={
    'face_landmarker.task':(MP+'face_landmarker/face_landmarker/float16/1/face_landmarker.task','64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff'),
    'selfie_multiclass_256x256.tflite':(MP+'image_segmenter/selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite','c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0'),
    'face_detection_yunet_2023mar.onnx':(CV+'face_detection_yunet/face_detection_yunet_2023mar.onnx','8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'),
    'face_recognition_sface_2021dec.onnx':(CV+'face_recognition_sface/face_recognition_sface_2021dec.onnx','0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79'),
}
def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1<<20),b''): h.update(b)
    return h.hexdigest()
def main():
    os.makedirs(DIR,exist_ok=True); bad=0
    for name,(url,want) in FILES.items():
        dst=os.path.join(DIR,name)
        if os.path.exists(dst) and sha(dst)==want: print(f'OK (already there)  {name}'); continue
        tmp=dst+'.part'
        try:
            print(f'Downloading  {name}',flush=True)
            with urllib.request.urlopen(url,timeout=60) as r,open(tmp,'wb') as f:
                while b:=r.read(1<<20): f.write(b)
            got=sha(tmp)
            if got!=want: raise ValueError(f'SHA-256 does not match. Expected {want}, got {got}')
            os.replace(tmp,dst); print(f'OK  {name}')
        except Exception as e:
            bad+=1; print(f'FAILED  {name}: {e}\n        {url}',file=sys.stderr)
            if os.path.exists(tmp): os.unlink(tmp)
    if bad: raise SystemExit(f'{bad} file(s) failed. Run this script again.')
if __name__=='__main__': main()
