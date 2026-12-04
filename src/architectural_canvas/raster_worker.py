# SPDX-License-Identifier: Apache-2.0
# Adapted from ArchJIA 0.8.0: use installed Pillow, no bundled-runtime paths.
"""Deterministic raster validation/crop/composite in an isolated PIL process.

This worker does not generate pictures, call a model, or edit native geometry.
"""
from pathlib import Path
import hashlib,json,sys,warnings
MAX_BYTES=16*1024*1024
MAX_PIXELS=32*1024*1024

def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def run(params):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS=MAX_PIXELS
    warnings.simplefilter('error',Image.DecompressionBombWarning)
    def read(path):
        path=Path(path)
        if not path.is_file() or path.is_symlink() or not 0<path.stat().st_size<=MAX_BYTES:
            raise ValueError('Use a regular PNG/JPEG file no larger than 16 MiB')
        with path.open('rb') as stream:magic=stream.read(12)
        if not (magic.startswith(b'\x89PNG\r\n\x1a\n') or magic.startswith(b'\xff\xd8\xff')):
            raise ValueError('Only actual PNG/JPEG raster data is accepted')
        with Image.open(path) as image:
            if image.format not in ('PNG','JPEG') or getattr(image,'n_frames',1)!=1:raise ValueError('Use one PNG/JPEG frame')
            width,height=image.size
            if not 1<=width<=8192 or not 1<=height<=8192 or width*height>MAX_PIXELS:raise ValueError('Image dimensions exceed canvas limits')
            image.verify()
        with Image.open(path) as image:
            if image.getexif().get(274,1)!=1:raise ValueError('This image has EXIF rotation; export an upright PNG/JPEG before importing so regional coordinates stay accurate')
            out=image.convert('RGBA');out.load()
        return out,{'width':width,'height':height,'sha256':digest(path),'bytes':path.stat().st_size,'mime':'image/png' if magic.startswith(b'\x89PNG') else 'image/jpeg'}
    def region(value,size):
        if not isinstance(value,dict) or set(value)!={'x','y','width','height'} or any(type(v) is not int for v in value.values()):raise ValueError('Region uses integer image pixels')
        x,y,w,h=(value[k] for k in ('x','y','width','height'))
        if min(x,y)<0 or min(w,h)<=0 or x+w>size[0] or y+h>size[1]:raise ValueError('Region exceeds the source image')
        return (x,y,x+w,y+h)
    source,info=read(params['source']);action=params['action']
    if action=='inspect':return {'ok':True,**info}
    output=Path(params['output'])
    if output.exists() or not output.parent.is_dir():raise ValueError('Use a new output in an existing directory')
    if action=='crop':
        source.crop(region(params['region'],source.size)).save(output,format='PNG')
        return {'ok':True,**read(output)[1],'source_sha256':info['sha256'],'deterministic_preparation_only':True}
    if action!='composite':raise ValueError('Unknown raster preparation action')
    generated,generated_info=read(params['result']);box=region(params['region'],source.size)
    expected=(box[2]-box[0],box[3]-box[1]);resized=generated.size!=expected
    if resized and params.get('fit_to_region') is not True:raise ValueError('Generated result dimensions differ; explicitly authorize fit_to_region to resize')
    if resized:generated=generated.resize(expected,Image.Resampling.LANCZOS)
    composite=source.copy();composite.paste(generated,box[:2]);composite.save(output,format='PNG')
    # Mask the permitted rectangle identically before comparing actual pixels.
    before=source.copy();after=composite.copy();before.paste((0,0,0,0),box);after.paste((0,0,0,0),box)
    before_raw=before.tobytes();after_raw=after.tobytes()
    if before_raw!=after_raw:raise ValueError('Pixels outside the selected region changed')
    if digest(params['source'])!=info['sha256']:raise ValueError('The original source file changed during composition')
    return {'ok':True,**read(output)[1],'source_sha256':info['sha256'],'generated_sha256':generated_info['sha256'],
        'generated_dimensions':[generated_info['width'],generated_info['height']], 'result_resized_to_region':resized,
        'resize_method':'LANCZOS' if resized else None,'outside_pixels_unchanged':True,
        'outside_rgba_sha256':hashlib.sha256(before_raw).hexdigest(),'native_model_modified':False,
        'scope':'RGBA source pixels outside the rectangle are byte-identical; AI content inside the rectangle is separately supplied.'}

if __name__=='__main__':
    try:out=run(json.load(sys.stdin))
    except Exception as error:out={'ok':False,'error':str(error),'model_api_called':False}
    sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(out,ensure_ascii=False))
    raise SystemExit(0 if out['ok'] else 1)
