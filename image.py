"""Image input and output (PNG and JPEG) with Pillow. Untouched pixels of a PNG keep their exact values."""
import html,io,json,os,re,xml.etree.ElementTree as ET,cv2,numpy as np
from PIL import Image
from video import Stop
Image.MAX_IMAGE_PIXELS=None             # read() has its own limit
PIXELS,SIDE=100_000_000,32_000          # largest image. OpenCV cannot use a side above 32767
QUALITY=97                              # JPEG quality. The color is not subsampled
EXT={'PNG':('.png',),'JPEG':('.jpg','.jpeg')}
TURN={2:0,3:3,4:1,5:5,6:4,7:6,8:2}       # EXIF orientation -> Pillow transpose method
FTYP={b'heic':'HEIC',b'heix':'HEIC',b'hevc':'HEIC',b'heim':'HEIC',b'heis':'HEIC',b'mif1':'HEIC',b'msf1':'HEIC',b'avif':'AVIF',b'avis':'AVIF'}
# The mark for AI-made images: the DigitalSourceType of IPTC. It is in the XMP data, or in the C2PA data, or in both
AI={k.lower().encode():k for k in('trainedAlgorithmicMedia','compositeWithTrainedAlgorithmicMedia','algorithmicMedia','compositeSynthetic')}
MARK=re.compile(rb'(?i)digitalsourcetype(?:/|\W{1,40})('+b'|'.join(AI)+b')')
# The AIGC label of the Chinese standard GB 45438-2025. The practice guide TC260-PG-20259A gives three places: the property TC260:AIGC in the XMP data, the UserComment in the EXIF data, and a PNG text chunk with the name AIGC
TC260='http://www.tc260.org.cn/ns/AIGC/1.0/'
def _aigc_xmp(b):                       # the text of TC260:AIGC, or None
    b=b.strip(b'\0 \r\n\t'); v=None
    if not b or b'<!DOCTYPE' in b or b'<!ENTITY' in b: return None
    try:
        for e in ET.fromstring(b).iter():
            v=e.attrib.get('{%s}AIGC'%TC260) or(''.join(e.itertext()).strip() if e.tag=='{%s}AIGC'%TC260 else None)
            if v: break
    except (ET.ParseError,ValueError,LookupError):              # damaged XMP data
        m=re.search(rb'<TC260:AIGC>(.*?)</TC260:AIGC>',b,re.S); v=html.unescape(m[1].decode('utf-8','replace')).strip() if m else None
    return v if v and len(v.encode())<50000 else None
def _aigc_exif(exif):                   # (UserComment, byte order) if it holds the label, or None. Other programs use this field for prompts and notes, so read it as JSON
    raw=exif.get_ifd(0x8769).get(0x9286) or exif.get(0x9286)
    if isinstance(raw,str): raw=raw.encode()
    if not raw or b'A\0I\0G\0C' not in raw and b'AIGC' not in raw or len(raw)>50000: return None
    head,body=(raw[:8],raw[8:]) if raw[:8] in(b'ASCII\0\0\0',b'UNICODE\0',b'\0'*8) else (b'',raw)
    for code in(('utf-16-le','utf-16-be','utf-8') if head==b'UNICODE\0' else ('utf-8',)):
        try: d=json.loads(body.decode(code).strip('\0 \ufeff'))
        except ValueError: continue
        if not isinstance(d,dict) or 'AIGC' not in d: return None
        if len(d)>1: raw=b'ASCII\0\0\0'+json.dumps({'AIGC':d['AIGC']}).encode()        # leave the other entries out
        return raw,exif.endian
    return None
def _xmp(ai,aigc):                      # an XMP packet with these two marks only
    a=f' xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" Iptc4xmpExt:DigitalSourceType="http://cv.iptc.org/newscodes/digitalsourcetype/{ai}"' if ai else ''
    b=f'<TC260:AIGC xmlns:TC260="{TC260}">{html.escape(aigc,False)}</TC260:AIGC>' if aigc else ''
    return (XMP%(a,b)).encode() if a or b else None
XMP='<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about=""%s>%s</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
def _mark(*data):                       # the first data with a mark counts. In C2PA data, the newest entry is the last one
    return next((AI[m[-1].lower()] for m in(MARK.findall(d) for d in data) if m),None)
ANIMATED='This is an animated image. The tool supports still images only. Convert it to MP4 first'
def kind(path):
    """Return the image format from the content of the file, not from its name. None: not an image, so possibly a video."""
    try:
        with open(path,'rb') as f: b=f.read(32)
    except OSError: return None
    for sign,name in((b'\x89PNG\r\n\x1a\n','PNG'),(b'\xff\xd8\xff','JPEG'),(b'GIF8','GIF'),(b'II*\0','TIFF'),(b'MM\0*','TIFF'),(b'8BPS','PSD'),(b'\xff\x0a','JPEG XL'),(b'\0\0\0\x0cJXL ','JPEG XL'),(b'\0\0\0\x0cjP  ','JPEG 2000')):
        if b.startswith(sign): return name
    if b[:4]==b'RIFF' and b[8:12]==b'WEBP': return 'WebP'
    if b[:2]==b'BM' and b[14:18] in(b'\x0c\0\0\0',b'\x28\0\0\0',b'\x6c\0\0\0',b'\x7c\0\0\0'): return 'BMP'
    return FTYP.get(b[8:12]) if b[4:8]==b'ftyp' else None
def _parts(b,fmt):                      # the metadata parts of the file: (name or marker, data)
    if fmt=='PNG':
        i=8
        while i+8<=len(b):
            n=int.from_bytes(b[i:i+4],'big'); k=b[i+4:i+8]
            if k!=b'IDAT': yield k,b[i+8:i+8+n]
            i+=n+12
        return
    i=2
    while i+4<=len(b) and b[i]==0xff:
        m=b[i+1]
        if m==0xff: i+=1; continue
        if m in(0xda,0xd9): return      # the image data starts here
        n=int.from_bytes(b[i+2:i+4],'big'); yield m,b[i+4:i+2+n]; i+=2+n
def read(path):
    """Return dict(im, alpha, w, h, format, ...). im is BGR in the correct orientation. A problem that the user can solve raises Stop."""
    fmt=kind(path)
    with open(path,'rb') as f: raw=f.read()
    try: animated=fmt in('GIF','WebP') and Image.open(io.BytesIO(raw),formats=[fmt.upper()]).n_frames>1
    except Exception: animated=False
    if fmt not in EXT and not animated: raise Stop('image_format',f"The tool cannot read {fmt or 'this type of'} images. Save the image as PNG or JPEG first")
    if animated: raise Stop('image_animated',ANIMATED)
    parts=list(_parts(raw,fmt)); c2pa=[(k,d) for k,d in parts if k==b'caBX' or (k==0xeb and d[:2]==b'JP')]; d=dict(parts)
    if not any(b'c2pa' in x for _,x in c2pa): c2pa=[]
    if fmt=='PNG':
        deep=d.get(b'IHDR',b'').ljust(9,b'\0')[8]>8 or d.get(b'cICP',b'\0\0')[1:2] in(b'\x10',b'\x12')      # 16 is PQ and 18 is HLG
        if b'acTL' in d: raise Stop('image_animated',ANIMATED)
    else: deep=any(k in range(0xc0,0xd0) and k not in(0xc4,0xc8,0xcc) and x[:1]!=b'\x08' for k,x in parts)
    if deep: raise Stop('image_depth','This image has more than 8 bits per color, or it is an HDR image. The tool supports 8-bit SDR images only. Save the image as 8-bit SDR first')
    try:
        im=Image.open(io.BytesIO(raw),formats=['PNG','JPEG','MPO'])
        if im.mode=='CMYK': raise Stop('image_cmyk','This is a CMYK image. The tool supports RGB and gray images only. Convert the image to RGB first')
        if im.width*im.height>PIXELS or max(im.size)>SIDE: raise Stop('image_large',f'This image is too large: {im.width}x{im.height}. The limit is {PIXELS//1000000} million pixels, and {SIDE} pixels for each side. Make the image smaller first')
        im.load(); gray=im.mode in('1','L','LA'); info=im.info; clear='A' in im.mode or 'transparency' in info; more=getattr(im,'n_frames',1)>1
        turn=note=None
        try: exif=im.getexif(); turn=TURN.get(exif.get(0x112)); note=_aigc_exif(exif)
        except Exception: pass          # damaged EXIF data: use the image as it is
        im=im.convert('RGBA' if clear else 'RGB')
        if turn is not None: im=im.transpose(turn)
    except Stop: raise
    except Exception as e: raise Stop('image_damaged',f'The tool cannot read this image. The file is possibly damaged ({type(e).__name__})')
    xmp=info.get('xmp') or info.get('XML:com.adobe.xmp') or b''; xmp=xmp.encode() if isinstance(xmp,str) else xmp
    ai=_mark(xmp+b''.join(x for k,x in parts if k==0xe1 and x[:20]==b'http://ns.adobe.com/'),b''.join(x for _,x in c2pa))
    a=np.array(im); keep=[(k,d[k]) for k in(b'cHRM',b'gAMA',b'sRGB',b'cICP') if k in d]
    return dict(im=np.ascontiguousarray(a[...,2::-1]),alpha=a[...,3].copy() if clear else None,w=a.shape[1],h=a.shape[0],format=fmt,gray=gray,icc=info.get('icc_profile'),dpi=info.get('dpi'),color=keep,c2pa=c2pa,ai=ai,aigc=dict(xmp=_aigc_xmp(xmp),exif=note,chunks=[(k,x) for k,x in parts if k in(b'tEXt',b'iTXt',b'zTXt') and x[:5]==b'AIGC\0']),more=more)
def encode(pic,im,fmt=None,level=6):
    """Return the file content for the image im. The size, color profile, alpha channel, C2PA data and AI marks come from pic. The rest of the EXIF, XMP and text data (location, camera, prompt) are left out.

    The C2PA data is a copy without changes. It does not match the new pixels, so a check reports it as invalid."""
    fmt=fmt or pic['format']; a=im[...,::-1]; opt=dict(icc_profile=pic['icc'])
    if pic['dpi']: opt['dpi']=pic['dpi']
    out=Image.fromarray(np.ascontiguousarray(a if pic['alpha'] is None else np.dstack([a,pic['alpha']])))
    if pic['gray']: out=out.convert('L' if pic['alpha'] is None else 'LA')
    c2pa=pic['c2pa'] if fmt==pic['format'] else []; g=pic['aigc']; xmp=_xmp(pic['ai'],g['xmp']); f=io.BytesIO()
    if g['exif']: e=Image.Exif(); e[0x8769]={0x9286:g['exif'][0]}; e.endian=g['exif'][1]; opt['exif']=e
    if fmt=='PNG':
        from PIL.PngImagePlugin import PngInfo
        p=PngInfo()
        for k,d in pic['color']+c2pa+g['chunks']: p.add(k,d)
        if xmp: p.add_itxt('XML:com.adobe.xmp',xmp.decode())
        out.save(f,'PNG',pnginfo=p,compress_level=level,**opt)
    else:
        if xmp: opt['xmp']=xmp
        out.save(f,'JPEG',quality=QUALITY,subsampling=0,extra=b''.join(b'\xff\xeb'+(len(d)+2).to_bytes(2,'big')+d for _,d in c2pa),**opt)
    return f.getvalue()
def write(path,data):                   # never overwrites
    with open(path,'xb') as f:
        try: f.write(data); f.flush()
        except BaseException: os.unlink(path); raise
