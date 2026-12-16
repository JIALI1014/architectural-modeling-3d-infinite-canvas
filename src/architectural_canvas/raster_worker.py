# SPDX-License-Identifier: Apache-2.0
# Adapted from ArchJIA 0.8.0: use installed Pillow and verify protected rectangles.
"""Deterministic raster validation/crop/composite in an isolated PIL process.

This worker does not generate pictures, call a model, or edit native geometry.
"""
from pathlib import Path
import hashlib,json,sys,warnings
MAX_BYTES=16*1024*1024
MAX_PIXELS=32*1024*1024
MAX_PROTECTED_REGIONS=8

def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def region_box(value,size):
    """Validate a rectangle in full source pixels and return half-open bounds."""
    if not isinstance(value,dict) or set(value)!={'x','y','width','height'} or any(type(v) is not int for v in value.values()):
        raise ValueError('Region requires integer image pixels: x,y,width,height')
    x,y,w,h=(value[k] for k in ('x','y','width','height'))
    if min(x,y)<0 or min(w,h)<=0 or x+w>size[0] or y+h>size[1]:
        raise ValueError('Region exceeds the source image or allowed bounds')
    return x,y,x+w,y+h

def protected_boxes(values,box):
    """Check the union before creating a request, without decoding the image."""
    if not isinstance(values,list) or len(values)>MAX_PROTECTED_REGIONS:
        raise ValueError(f'protected_regions must be an array of at most {MAX_PROTECTED_REGIONS} rectangles')
    if not values:return []
    if box is None:raise ValueError('Protected rectangles require a selected region')
    boxes=[region_box(rect,box[2:]) for rect in values]
    if any(x<box[0] or y<box[1] for x,y,_,_ in boxes):
        raise ValueError('Each protected rectangle must be inside the selected region')
    # Coverage is constant between adjacent rectangle edges. Checking each
    # cell's top-left pixel handles overlaps with at most 17 x 17 probes.
    xs=sorted({edge for rect in [box,*boxes] for edge in rect[::2]})
    ys=sorted({edge for rect in [box,*boxes] for edge in rect[1::2]})
    for x in xs[:-1]:
        for y in ys[:-1]:
            if not any(left<=x<right and top<=y<bottom for left,top,right,bottom in boxes):
                return boxes
    raise ValueError('Protected rectangles must leave some of the selected region editable')

def verify_pixels(source,saved,box,protected):
    """Compare the decoded, saved PNG with the original, including all alpha values."""
    from PIL import Image,ImageChops
    if source.size!=saved.size:raise ValueError('Composite dimensions changed')
    editable=Image.new('L',source.size,0)
    editable.paste(255,box)
    for rect in protected:editable.paste(0,rect)
    protected_count=(box[2]-box[0])*(box[3]-box[1])-editable.histogram()[255]
    preserved_hash=hashlib.sha256()
    changed=0
    # Limit the extra RGBA buffers to 256 rows even for large viewport captures.
    for top in range(0,source.height,256):
        strip=(0,top,source.width,min(top+256,source.height))
        before,after=source.crop(strip),saved.crop(strip)
        # Any changed channel counts once, including RGB under zero alpha.
        red,green,blue,alpha=ImageChops.difference(before,after).split()
        delta=ImageChops.lighter(ImageChops.lighter(red,green),ImageChops.lighter(blue,alpha))
        changed+=before.width*before.height-delta.histogram()[0]
        mask=editable.crop(strip)
        before.paste((0,0,0,0),mask=mask)
        after.paste((0,0,0,0),mask=mask)
        raw=before.tobytes()
        if raw!=after.tobytes():raise ValueError('Pixels outside the edit or inside a protected rectangle changed')
        preserved_hash.update(raw)
    evidence={'outside_pixels_unchanged':True,'outside_rgba_sha256':preserved_hash.hexdigest(),
              'protected_pixel_count':protected_count,'changed_pixel_count':changed}
    if protected:evidence['protected_pixels_verified']=True
    return evidence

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
    source,info=read(params['source']);action=params['action']
    if action=='inspect':return {'ok':True,**info}
    output=Path(params['output'])
    if output.exists() or not output.parent.is_dir():raise ValueError('Use a new output in an existing directory')
    if action=='crop':
        source.crop(region_box(params['region'],source.size)).save(output,format='PNG')
        return {'ok':True,**read(output)[1],'source_sha256':info['sha256'],'deterministic_preparation_only':True}
    if action!='composite':raise ValueError('Unknown raster preparation action')
    generated,generated_info=read(params['result']);box=region_box(params['region'],source.size)
    protected=protected_boxes(params.get('protected_regions',[]),box)
    expected=(box[2]-box[0],box[3]-box[1]);resized=generated.size!=expected
    if resized and params.get('fit_to_region') is not True:raise ValueError('Generated result dimensions differ; explicitly authorize fit_to_region to resize')
    if resized:generated=generated.resize(expected,Image.Resampling.LANCZOS)
    composite=source.copy()
    composite.paste(generated,box[:2])
    for rect in protected:composite.paste(source.crop(rect),rect)
    composite.save(output,format='PNG')
    del composite,generated
    saved,saved_info=read(output)
    verification=verify_pixels(source,saved,box,protected)
    if digest(params['source'])!=info['sha256']:raise ValueError('The original source file changed during composition')
    return {'ok':True,**saved_info,**verification,'source_sha256':info['sha256'],'generated_sha256':generated_info['sha256'],
        'generated_dimensions':[generated_info['width'],generated_info['height']], 'result_resized_to_region':resized,
        'resize_method':'LANCZOS' if resized else None,'native_model_modified':False,
        'scope':'RGBA pixels outside the selected region and inside any protected rectangles are byte-identical to the source.'}

if __name__=='__main__':
    try:out=run(json.load(sys.stdin))
    except Exception as error:
        # Pillow and filesystem exceptions can contain private absolute paths.
        message=str(error) if isinstance(error,ValueError) else 'Could not read or write a valid PNG/JPEG raster'
        out={'ok':False,'error':message,'model_api_called':False}
    sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(out,ensure_ascii=False))
    raise SystemExit(0 if out['ok'] else 1)
