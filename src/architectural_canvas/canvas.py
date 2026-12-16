# SPDX-License-Identifier: Apache-2.0
# Extracted and adapted from ArchJIA 0.8.0 by Architectural Canvas contributors.
# Changes: standalone sessions, plugin-reported captures and protected image regions.
"""Local screenshot-design sessions and source-bound image-edit requests.

No provider credentials, language-model caller, or native geometry edits live here.
"""
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime,timezone
import base64,hashlib,json,math,os,re,secrets,shutil,subprocess,sys,threading,time,uuid
from urllib import request as urlrequest
from urllib.error import HTTPError,URLError
from .raster_worker import protected_boxes,region_box

SCHEMA='architectural-design-canvas/1'
MAX_IMAGE_BYTES=16*1024*1024
MAX_CONDITION_LENGTH=1000
_OMITTED=object()
_REQUEST_FIELDS=('id','image_id','prompt','region','expected_result_dimensions','created_at',
                 'source_image_sha256','protected_regions','keep','check')
ID=re.compile(r'^[0-9a-f]{32}$')
SHA=re.compile(r'^[0-9a-f]{64}$')
_OWNED_CHILDREN={}

def now():return datetime.now(timezone.utc).isoformat()
def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def encoded(value):return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode('utf-8')
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def linked(path):
    if not path.exists() and not path.is_symlink():return False
    return path.is_symlink() or bool(getattr(path.lstat(),'st_file_attributes',0)&0x400)
def safe(root,relative):
    root=Path(root).resolve();parts=Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(p in ('.','..') or ':' in p for p in parts):raise ValueError('Invalid owned canvas path')
    path=root
    for part in parts:
        path=path/part
        if linked(path):raise ValueError('Canvas files may not redirect through links')
    if not path.resolve().is_relative_to(root):raise ValueError('Canvas path escapes its session')
    return path
def atomic(path,value):
    path=Path(path);temp=path.with_name('.'+path.name+'-'+uuid.uuid4().hex)
    with temp.open('xb') as stream:stream.write(encoded(value))
    temp.replace(path)
def key(value):
    if not isinstance(value,str) or not ID.fullmatch(value):raise ValueError('Use a canvas session/image/request ID returned by this project')
    return value
def sha_key(value):
    if not isinstance(value,str) or not SHA.fullmatch(value):raise ValueError('An exact lowercase SHA-256 is required')
    return value
def folder(root,session_id):
    return safe(Path(root),'sessions/'+key(session_id))
def load(root,session_id):
    location=folder(root,session_id);data=read(safe(location,'session.json'))
    if data.get('schema_version')!=SCHEMA or data.get('session_id')!=session_id or Path(data.get('root','')).resolve()!=Path(root).resolve():raise ValueError('Canvas session identity differs')
    return location,data
@contextmanager
def lease(location):
    lock=safe(location,'operation.lock');deadline=time.monotonic()+3
    while True:
        try:stream=lock.open('xb');break
        except FileExistsError:
            if time.monotonic()>=deadline:raise ValueError('Canvas operation is pending; inspect its receipt before retrying')
            time.sleep(.03)
    try:
        with stream:stream.write(str(os.getpid()).encode())
        yield
    finally:lock.unlink()

def worker(root,params):
    root=Path(root).resolve();python=Path(sys.executable)
    result=subprocess.run([str(python),'-X','utf8','-B',str(Path(__file__).with_name('raster_worker.py'))],
        input=json.dumps(params,ensure_ascii=False),capture_output=True,text=True,encoding='utf-8',timeout=40,
        creationflags=0x08000000 if os.name=='nt' else 0)
    try:data=json.loads(result.stdout)
    except ValueError:raise ValueError('The raster preparation worker did not return a valid receipt')
    if result.returncode or data.get('ok') is not True:raise ValueError(data.get('error','Raster preparation failed'))
    return data

def create(root,application):
    root=Path(root).resolve()
    if application not in ('browser','sketchup','rhino'):raise ValueError('Select browser, sketchup or rhino')
    ident=uuid.uuid4().hex;location=folder(root,ident);location.mkdir(parents=True,mode=0o700,exist_ok=False)
    for name in ('images','requests','evidence'):safe(location,name).mkdir(mode=0o700)
    data={'schema_version':SCHEMA,'session_id':ident,'root':str(root),'application':application,'created_at':now(),
        'images':[],'requests':[],'closed':False,'host':{'application':application,'connected':False,'observed_at':None,
        'capture_available':False,'capture_method':'import' if application=='browser' else 'host_menu',
        'connection_scope':'A local canvas service is not a native host connection.'}}
    atomic(safe(location,'session.json'),data)
    descriptor=os.open(safe(location,'token'),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(descriptor,'w',encoding='ascii') as stream:stream.write(secrets.token_hex(32))
    return ident

def _public_request(row):
    return {k:v for k,v in row.items() if k not in ('request_file','claim_file','completion_file','input_image_file','source_file')}
def state(root,session_id,private=False):
    location,data=load(root,session_id);images=[];requests=[]
    for item in data['images']:
        row={k:v for k,v in item.items() if k not in ('file','source_document')};row['url']='/api/image/'+key(item['id'])
        if private:
            row['image_path'] = str(_image_path(location,item))
            if item.get('source_document'):
                row['capture_document'] = item['source_document']
        images.append(row)
    for item in data['requests']:
        row=_public_request(item)
        if private:
            _,original=_request(location,data,item['id'],item['request_sha256'])
            row['input_image_path']=str(safe(location,original['input_image_file']))
            row['source_image_path']=str(_image_path(location,_image(data,original['image_id'])))
            row['request_path']=str(safe(location,item['request_file']))
        requests.append(row)
    return {'ok':True,'session_id':session_id,'images':images,'requests':requests,'host':data['host'],
        'visual_choices':data.get('visual_choices',{}),
        'closed':data['closed'],'model_api_called_by_canvas':False,'native_model_modified':False,
        'ai_route':'Current external MCP client explicitly reads, claims, edits with its image tool, then completes the request.'}
def _image(data,image_id):
    key(image_id)
    found=[r for r in data['images'] if r['id']==image_id]
    if len(found)!=1:raise ValueError('Image is not in this canvas session')
    return found[0]
def _image_path(location,image):
    path=safe(location,image['file'])
    if not path.is_file() or digest(path)!=image['sha256']:raise ValueError('Canvas source image bytes changed; preserve and import a new source')
    return path
def image_file(root,session_id,image_id):
    location,data=load(root,session_id);image=_image(data,image_id)
    return _image_path(location,image),image['mime']
def _append_image(data,relative,info,label,parent_id=None,kind='import',source_document=None):
    ident=Path(relative).stem
    row={'id':ident,'file':relative,'width':info['width'],'height':info['height'],'mime':info['mime'],
        'sha256':info['sha256'],'label':label[:120],'x':float(80+len(data['images'])*100),'y':float(80+len(data['images'])*60),
        'parent_id':parent_id,'source_kind':kind,'created_at':now()}
    if source_document:row['source_document']=source_document
    if data['images']:
        # New cards should not hide the source under the proposed facade.
        rightmost=max(i['x'] for i in data['images'])+490
        row['x']=min(rightmost,1000000)
        row['y']=_image(data,parent_id)['y'] if parent_id else 80
    data['images'].append(row);return row
def _active(data):
    if data['closed']:raise ValueError('This canvas is closed; open another session without replacing its images')

def import_data(root,session_id,data_url,label='Imported image',*,_observation=None):
    if not isinstance(data_url,str) or len(data_url)>MAX_IMAGE_BYTES*4//3+100:raise ValueError('Image upload is too large')
    match=re.fullmatch(r'data:image/(png|jpeg);base64,([A-Za-z0-9+/=\r\n]+)',data_url)
    if not match:raise ValueError('Import one PNG/JPEG data URL')
    try:raw=base64.b64decode(match[2],validate=True)
    except ValueError:raise ValueError('Invalid raster data encoding')
    if not 0<len(raw)<=MAX_IMAGE_BYTES:raise ValueError('Image is empty or larger than 16 MiB')
    if not isinstance(label,str) or len(label)>120:raise ValueError('Image label is limited to 120 characters')
    location,_=load(root,session_id)
    with lease(location):
        _,data=load(root,session_id);_active(data)
        if len(data['images'])>=200:raise ValueError('This canvas already has 200 image cards; open another session')
        ident=uuid.uuid4().hex;relative='images/'+ident+('.png' if match[1]=='png' else '.jpg');path=safe(location,relative)
        with path.open('xb') as stream:stream.write(raw)
        info=worker(root,{'action':'inspect','source':str(path)})
        if info['mime']!='image/'+match[1]:raise ValueError('Declared upload MIME differs from raster bytes')
        image=_append_image(data,relative,info,label or 'Imported image')
        # Make the evidence and image visible together to readers of this session.
        if _observation:
            application, document = _observation
            image.update(source_kind='native_capture_reported', source_document=dict(document))
            if 'selection' in document:
                image.update(selection_count=len(document['selection']),
                             selection_sha256=hashlib.sha256(encoded([application, document])).hexdigest())
            data['host']={'application':application,'connected':False,'capture_available':False,'capture_method':'host_menu',
                'observed_at':now(),'last_capture_reported':True,
                'document':{k:v for k,v in document.items() if k!='selection'},
                'connection_scope':'Plugin-reported capture only. No live selection or geometry attestation.'}
            atomic(safe(location,'evidence/'+image['id']+'.json'),{'application':application,'document_before':document,
                'document_after':document,'native_geometry_write_requested':False,'evidence_kind':'plugin_report_not_independent_attestation'})
        atomic(location/'session.json',data)
    return {'ok':True,'image_id':image['id'],'state':state(root,session_id)}

def capture(root,session_id,native_factory=None):
    raise ValueError('Use the Capture viewport command in the SketchUp/Rhino plugin, or import a screenshot. This server cannot directly operate a host.')

def native_capture(root,session_id,application,reported_session,document,document_after,data_url,label='Viewport capture'):
    location,initial=load(root,session_id)
    if application not in ('sketchup','rhino') or application!=initial['application'] or reported_session!=session_id:
        raise ValueError('Native capture application/session differs from this paired canvas')
    def valid(value):
        if not isinstance(value,dict) or set(value)-{'selection'}!={'title','process_id','document_id'}:
            return False
        if 'selection' in value:
            ids = value['selection']
            if not isinstance(ids,list) or not 1 <= len(ids) <= 128:
                return False
            pattern = (r'[1-9][0-9]{0,19}(?:/[1-9][0-9]{0,19}){0,31}' if application=='sketchup'
                       else r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}')
            if any(not isinstance(i,str) or not re.fullmatch(pattern,i) or i==str(uuid.UUID(int=0)) for i in ids):
                return False
            if ids != sorted(set(ids)):
                return False
        return isinstance(value['title'],str) and len(value['title'])<=512 and type(value['process_id']) is int and value['process_id']>0 and isinstance(value['document_id'],str) and 1<=len(value['document_id'])<=256
    if not valid(document) or not valid(document_after) or document!=document_after:
        raise ValueError('Matching before/after native document observations are required')
    result = import_data(root,session_id,data_url,label,_observation=(application, document))
    return dict(result, native_model_modified=False)

def move(root,session_id,image_id,x,y):
    if any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1000000 for v in (x,y)):raise ValueError('Canvas coordinates must be finite and bounded')
    location,_=load(root,session_id)
    with lease(location):
        _,data=load(root,session_id);_active(data);image=_image(data,image_id);image.update(x=float(x),y=float(y));atomic(location/'session.json',data)
    return {'ok':True,'state':state(root,session_id)}
def _condition(name,value):
    if not isinstance(value,str) or len(value)>MAX_CONDITION_LENGTH or '\0' in value:
        raise ValueError(f'{name} must be a string of at most {MAX_CONDITION_LENGTH} characters')
    return value.strip()

def _request_fields(record):
    # Older /1 requests omit the optional correction fields; preserve their exact hash.
    return {k:record[k] for k in _REQUEST_FIELDS if k in record}

def request_edit(root,session_id,image_id,prompt,region=None,protected_regions=_OMITTED,keep='',check=''):
    if not isinstance(prompt,str) or not 1<=len(prompt.strip())<=4000 or '\0' in prompt:raise ValueError('Enter an edit request of 1..4000 characters')
    keep,check=_condition('keep',keep),_condition('check',check)
    if protected_regions is _OMITTED:protected_regions=[]
    location,_=load(root,session_id)
    with lease(location):
        _,data=load(root,session_id);_active(data);image=_image(data,image_id);source=_image_path(location,image)
        box=region_box(region,(image['width'],image['height'])) if region is not None else None
        protected_boxes(protected_regions,box)
        if region is not None:region=dict(region)
        protected_regions=[dict(rect) for rect in protected_regions]
        if len(data['requests'])>=200:raise ValueError('This canvas already has 200 edit requests; open another session')
        ident=uuid.uuid4().hex;sub=safe(location,'requests/'+ident);sub.mkdir()
        input_file=image['file'];dimensions=[image['width'],image['height']]
        if region:
            input_file='requests/'+ident+'/region-source.png'
            worker(root,{'action':'crop','source':str(source),'output':str(safe(location,input_file)),'region':region})
            dimensions=[region['width'],region['height']]
        original={'schema_version':'architectural-canvas-edit-request/1','id':ident,'session_id':session_id,'image_id':image_id,
            'source_image_sha256':image['sha256'],'input_image_file':input_file,'input_image_sha256':digest(safe(location,input_file)),
            'prompt':prompt.strip(),'region':region,'expected_result_dimensions':dimensions,'created_at':now(),
            'protected_regions':protected_regions,'keep':keep,'check':check,
            'source_document':image.get('source_document'),'native_geometry_write_authorized':False,
            'instruction':'Edit the supplied image with an actual available image-editing tool. Register its real saved result. Native model edits are separate.'}
        original_path=sub/'request.json'
        with original_path.open('xb') as stream:stream.write(encoded(original))
        row=_request_fields(original)
        row.update(status='pending_current_client',request_sha256=digest(original_path),request_file='requests/'+ident+'/request.json',result_image_id=None)
        data['requests'].append(row);atomic(location/'session.json',data)
    return {'ok':True,'request':_public_request(row),'state':state(root,session_id),'model_api_called':False}
def _request(location,data,request_id,expected):
    key(request_id);sha_key(expected)
    matches=[r for r in data['requests'] if r['id']==request_id]
    if len(matches)!=1:raise ValueError('Request does not belong to this canvas')
    row=matches[0];path=safe(location,row['request_file'])
    if row['request_sha256']!=expected or digest(path)!=expected:raise ValueError('The reviewed request changed')
    original=read(path)
    if original.get('id')!=request_id or original.get('session_id')!=data['session_id']:raise ValueError('Request identity differs')
    if encoded(_request_fields(row))!=encoded(_request_fields(original)):raise ValueError('The reviewed request summary changed')
    image=_image(data,original['image_id']);source=_image_path(location,image)
    if image.get('source_document')!=original.get('source_document'):
        raise ValueError('Source capture document or selection changed')
    if digest(source)!=original['source_image_sha256'] or digest(safe(location,original['input_image_file']))!=original['input_image_sha256']:raise ValueError('Request source/crop image changed')
    return row,original
def claim(root,session_id,request_id,request_sha256):
    location,_=load(root,session_id)
    with lease(location):
        _,data=load(root,session_id);_active(data);row,original=_request(location,data,request_id,request_sha256)
        if row['status']!='pending_current_client':raise ValueError('Request was already claimed or completed; do not replay image generation automatically')
        claim_id=uuid.uuid4().hex;claim_file='requests/'+request_id+'/claim.json'
        with safe(location,claim_file).open('xb') as stream:stream.write(encoded({'claim_id':claim_id,'request_sha256':request_sha256,'claimed_at':now(),'automatic_replay':False}))
        row.update(status='claimed',claim_id=claim_id,claim_file=claim_file);atomic(location/'session.json',data)
    response=_public_request(row);response.update(input_image_path=str(safe(location,original['input_image_file'])),source_image_path=str(_image_path(location,_image(data,original['image_id']))))
    return {'ok':True,'request':response,'model_api_called':False,'native_geometry_write_authorized':False}

def complete(root,session_id,request_id,request_sha256,claim_id,result_path,result_sha256,fit_to_region=False):
    key(claim_id);sha_key(result_sha256)
    if type(fit_to_region) is not bool:raise ValueError('fit_to_region must be an explicit boolean')
    supplied=Path(result_path)
    if not supplied.is_absolute() or not supplied.is_file() or linked(supplied) or not 0<supplied.stat().st_size<=MAX_IMAGE_BYTES:raise ValueError('Provide a real saved raster result file no larger than 16 MiB')
    if digest(supplied)!=result_sha256:raise ValueError('Generated result bytes differ from the reviewed SHA-256')
    location,_=load(root,session_id)
    with lease(location):
        _,data=load(root,session_id);_active(data);row,original=_request(location,data,request_id,request_sha256)
        if row['status']!='claimed' or row.get('claim_id')!=claim_id:raise ValueError('An unchanged claimed request is required; completed requests cannot replay')
        if read(safe(location,row['claim_file'])).get('claim_id')!=claim_id:raise ValueError('Claim record changed')
        supplied_info=worker(root,{'action':'inspect','source':str(supplied)})
        if len(data['images'])>=200:raise ValueError('This canvas already has 200 image cards; open another session')
        if not original['region'] and fit_to_region:raise ValueError('fit_to_region is only for an explicit rectangular region')
        if original['region'] and [supplied_info['width'],supplied_info['height']]!=original['expected_result_dimensions'] and not fit_to_region:
            raise ValueError('Generated result dimensions differ; explicitly authorize fit_to_region for a rectangular region')
        # Keep the raw supplied output even when deterministic compositing is needed.
        generated=safe(location,'requests/'+request_id+'/generated-result'+('.png' if supplied_info['mime']=='image/png' else '.jpg'))
        if generated.exists():raise ValueError('This completion was already submitted; inspect its evidence rather than replay')
        with supplied.open('rb') as src,generated.open('xb') as dst:shutil.copyfileobj(src,dst)
        if digest(generated)!=result_sha256:raise ValueError('Generated file changed while copying; preserved completion needs review')
        supplied_info=worker(root,{'action':'inspect','source':str(generated)})
        if supplied_info['sha256']!=result_sha256:raise ValueError('Owned result bytes changed during validation; inspect the preserved completion')
        ident=uuid.uuid4().hex;relative='images/'+ident+('.png' if original['region'] else generated.suffix);output=safe(location,relative)
        if original['region']:
            evidence=worker(root,{'action':'composite','source':str(_image_path(location,_image(data,original['image_id']))),
                'result':str(generated),'output':str(output),'region':original['region'],
                'protected_regions':original.get('protected_regions',[]),'fit_to_region':fit_to_region})
            info=evidence
        else:
            with generated.open('rb') as src,output.open('xb') as dst:shutil.copyfileobj(src,dst)
            info=supplied_info
            input_dimensions=original['expected_result_dimensions'];result_dimensions=[info['width'],info['height']]
            evidence={'ok':True,'result_resized_to_region':False,'whole_image_edit':True,'native_model_modified':False,
                'input_dimensions':input_dimensions,'result_dimensions':result_dimensions,
                'aspect_changed':input_dimensions[0]*result_dimensions[1]!=input_dimensions[1]*result_dimensions[0],
                'source_preserved_as_separate_card':True,'outside_pixel_preservation_claimed':False}
        _request(location,data,request_id,request_sha256)
        if digest(output)!=info['sha256']:raise ValueError('Result image changed before the completion could be registered')
        image=_append_image(data,relative,info,'Edited result · '+original['prompt'][:42],parent_id=original['image_id'],kind='image_edit_result')
        receipt={'schema_version':'architectural-canvas-edit-completion/1','request_sha256':request_sha256,'claim_id':claim_id,'result_sha256':result_sha256,
            'result_image_id':ident,'completed_at':now(),'image_tool_execution_attested_by_current_client':True,
            'model_api_called_by_canvas':False,'native_model_modified':False,'deterministic_composition':evidence}
        completion_file='requests/'+request_id+'/completion.json'
        with safe(location,completion_file).open('xb') as stream:stream.write(encoded(receipt))
        row.update(status='completed',result_image_id=image['id'],completed_at=receipt['completed_at'],completion_file=completion_file,composition=evidence)
        atomic(location/'session.json',data)
    return {'ok':True,'result_image_id':ident,'completion':receipt,'state':state(root,session_id),'native_model_modified':False}

def choose_visual(root, session_id, request_id, request_sha256, result_id, result_sha256,
                  previous_request_id, clear=False):
    """Save one review preference per source. This is neither an edit nor a model approval."""
    if type(clear) is not bool:
        raise ValueError("Use a boolean to clear a choice")
    if previous_request_id is not None:
        key(previous_request_id)
    key(result_id)
    sha_key(result_sha256)
    location, _ = load(root, session_id)
    with lease(location):
        _, data = load(root, session_id)
        _active(data)
        row, original = _request(location, data, request_id, request_sha256)
        source_id = original["image_id"]
        choices = data.setdefault("visual_choices", {})
        current = choices.get(source_id, {}).get("request_id")
        if current != previous_request_id or (clear and current != request_id):
            raise ValueError("The visual choice changed. Review the current choice first.")
        if row["status"] != "completed" or row.get("result_image_id") != result_id:
            raise ValueError("Only a completed proposal matching this request can be chosen")
        card = _image(data, result_id)
        receipt = read(safe(location, row["completion_file"]))
        evidence = receipt["deterministic_composition"]
        expected = evidence.get("sha256") if original["region"] else receipt["result_sha256"]
        if (card["parent_id"] != source_id or receipt["result_image_id"] != result_id
                or card["sha256"] != result_sha256 or expected != result_sha256
                or receipt["request_sha256"] != request_sha256 or row["composition"] != evidence):
            raise ValueError("Proposal evidence changed. Inspect this request before choosing.")
        _image_path(location, card)
        if clear:
            del choices[source_id]
        else:
            choices[source_id] = dict(request_id=request_id, request_sha256=request_sha256,
                result_image_id=result_id, result_sha256=result_sha256, chosen_at=now(),
                native_geometry_write_authorized=False)
        atomic(location / "session.json", data)
    return dict(ok=True, choice=choices.get(source_id), source_image_id=source_id,
                native_model_modified=False, native_geometry_write_authorized=False)


def mark_closed(root,session_id):
    location,_=load(root,session_id)
    with lease(location):
        _,data=load(root,session_id);data['closed']=True;data['closed_at']=now();atomic(location/'session.json',data)
    return {'ok':True,'images_preserved':True,'session_id':session_id}
def token(root,session_id):
    location,_=load(root,session_id);value=safe(location,'token').read_text(encoding='ascii').strip()
    if not SHA.fullmatch(value):raise ValueError('Canvas credential is invalid')
    return value
def endpoint(root,session_id):
    location,_=load(root,session_id);ready=read(safe(location,'ready.json'))
    if ready.get('session_id')!=session_id or type(ready.get('port')) is not int or not 1024<=ready['port']<=65535:raise ValueError('Canvas readiness identity is invalid')
    return 'http://127.0.0.1:'+str(ready['port']),ready
def remote(root,session_id,method='GET',path='/api/health',body=None):
    base,ready=endpoint(root,session_id);secret=token(root,session_id)
    req=urlrequest.Request(base+path,method=method,data=None if body is None else json.dumps(body).encode('utf-8'),
        headers={'Authorization':'Bearer '+secret,'Content-Type':'application/json','Origin':base})
    try:
        with urlrequest.urlopen(req,timeout=6) as reply:data=json.load(reply)
    except Exception as error:raise ValueError('Canvas service is unavailable; inspect its local session evidence, not an assumed live host') from error
    if data.get('ok') is not True:raise ValueError(data.get('error','Canvas request failed'))
    if path=='/api/health' and any(data.get(k)!=ready.get(k) for k in ('session_id','instance_nonce','server_source_sha256','core_source_sha256')):raise ValueError('Canvas listener identity changed')
    return data
def start(root,session_id):
    root=Path(root).resolve();location,_=load(root,session_id)
    ready_path=safe(location,'ready.json')
    if ready_path.exists():
        remote(root,session_id)
        _,ready=endpoint(root,session_id)
        if ready['server_source_sha256']!=digest(Path(__file__).with_name('server.py')) or ready['core_source_sha256']!=digest(Path(__file__)):raise ValueError('Canvas server source changed; explicitly close and start a new session')
        return
    command=[str(sys.executable),'-X','utf8','-B',str(Path(__file__).with_name('server.py')),'--root',str(root),'--session-id',session_id]
    with safe(location,'server.stdout.log').open('ab') as out,safe(location,'server.stderr.log').open('ab') as err:
        child=subprocess.Popen(command,cwd=root,stdout=out,stderr=err,creationflags=0x08000000 if os.name=='nt' else 0,close_fds=True)
    owned_key=(str(root),session_id);_OWNED_CHILDREN[owned_key]=child
    def reap():
        child.wait()
        if _OWNED_CHILDREN.get(owned_key) is child:_OWNED_CHILDREN.pop(owned_key,None)
    threading.Thread(target=reap,daemon=True).start()
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        if ready_path.exists():
            remote(root,session_id)
            return
        if child.poll() is not None:raise ValueError('Canvas helper exited; inspect its local server log')
        time.sleep(.1)
    raise ValueError('Canvas helper startup outcome is unknown; do not replay automatically')
def private_url(root,session_id):
    remote(root,session_id);base,_=endpoint(root,session_id)
    return base+'/#token='+token(root,session_id)

def close(root,session_id):
    # Wait only on a Popen handle created by this client, never a reused PID.
    child=_OWNED_CHILDREN.get((str(Path(root).resolve()),session_id))
    result=remote(root,session_id,'POST','/api/close',{})
    result['server_process_exit_verified']=False
    if child is not None:
        try:
            result['server_process_exit_verified']=child.wait(timeout=5) is not None
        except subprocess.TimeoutExpired:
            result['server_shutdown_pending']=True
    return result
def sessions(root):
    base=Path(root)/'sessions';out=[]
    if not base.is_dir():return out
    for candidate in sorted(base.iterdir(),key=lambda p:p.name)[-50:]:
        if not candidate.is_dir() or not ID.fullmatch(candidate.name) or linked(candidate):continue
        try:
            _,data=load(root,candidate.name)
            out.append({'session_id':candidate.name,'application':data['application'],'created_at':data['created_at'],'closed':data['closed'],
                'pending_requests':sum(r['status']=='pending_current_client' for r in data['requests'])})
        except (ValueError,OSError,KeyError):continue
    return out
