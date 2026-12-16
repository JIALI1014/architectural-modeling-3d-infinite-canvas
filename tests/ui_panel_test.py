# SPDX-License-Identifier: Apache-2.0
# Adapted from the ArchJIA 0.8.0 canvas UI regression tests.
"""Execute the shared canvas UI against delayed HTTP and DOM doubles.

These are UI logic tests, not proof of Eto/HtmlDialog or image-model execution.
"""
import json
from pathlib import Path
import re
import subprocess
import shutil
import unittest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
PANEL = ROOT / 'src/architectural_canvas/static/index.html'
HARNESS = r"""
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const ids={},nodes=[],requests=[],timers=[],cleared=[],history=[];
class Element {
 constructor(tag='div'){this.tagName=tag.toUpperCase();this.className='';this.style={};this.children=[];this.listeners={};this.attributes={};this.value='';this.textContent='';this.disabled=false;this.clientWidth=690;this.clientHeight=700;nodes.push(this)}
 appendChild(node){this.children.push(node);node.parentNode=this;return node}
 removeChild(node){this.children.splice(this.children.indexOf(node),1);node.parentNode=null}
 get firstChild(){return this.children[0]||null}
 setAttribute(key,value){this.attributes[key]=String(value)}
 getAttribute(key){return this.attributes[key]}
 addEventListener(name,fn){(this.listeners[name] ||= []).push(fn)}
 emit(name,extra={}){const event={button:0,clientX:0,clientY:0,target:this,prevented:false,preventDefault(){this.prevented=true},stopPropagation(){},...extra};(this.listeners[name]||[]).forEach(fn=>fn.call(this,event));return event}
 getBoundingClientRect(){return this.rect||{left:190,top:72,width:690,height:700}}
 contains(child){while(child){if(child===this)return true;child=child.parentNode}return false}
 click(){if(this.onclick&&!this.disabled)this.onclick()}
}
const allIds=input.html.matchAll(/\bid="([A-Za-z][A-Za-z0-9_-]*)"/g);
for(const hit of allIds)ids[hit[1]]=new Element(hit[1]==='prompt'?'textarea':'div');
const document=new Element('document');document.title='Canvas';document.getElementById=id=>ids[id];document.createElement=tag=>new Element(tag);
const window=new Element('window');window.location={hash:'#token=private-ui-test-token',pathname:'/canvas',search:''};
window.history={replaceState(...args){history.push(args)}};window.setInterval=fn=>{timers.push(fn);return timers.length};window.clearInterval=id=>cleared.push(id);
class XHR{
 constructor(){this.headers={}}
 open(method,url){this.method=method;this.url=url}
 setRequestHeader(key,value){this.headers[key]=value}
 send(body){this.body=body===null?null:JSON.parse(body);requests.push(this)}
}
class Reader{
 readAsDataURL(file){this.result=file.data_url||'data:image/png;base64,ZmFrZQ==';if(this.onload)this.onload()}
}
const context={window,document,XMLHttpRequest:XHR,FileReader:Reader,console};
vm.runInNewContext(input.script,context,{filename:'design-canvas-panel.js'});
const api=window.ArchitecturalCanvas;
const copy=value=>JSON.parse(JSON.stringify(value));
const fixture=(images=[{id:'source_a',width:1000,height:500,label:'Native viewport',x:0,y:0}],jobs=[])=>({ok:true,images,requests:jobs,host:{application:'rhino',capture_available:false,capture_method:'host_menu'}});
function reply(xhr,value,status=200){xhr.status=status;xhr.responseText=JSON.stringify(value);xhr.response={data_url:'data:image/png;base64,ZmFrZQ=='};xhr.onload()}
function last(method,path){return requests.filter(r=>r.method===method&&r.url===path).at(-1)}
function state(value){api.refresh();const request=last('GET','/api/state');reply(request,value)}
function ready(value=fixture()){reply(requests[0],value)}
function card(id){return ids.world.children.find(node=>node.attributes['data-image-id']===id)}
function beginRegion(){ids.regionMode.click();const photo=card('source_a').children[1];photo.rect={left:230,top:180,width:400,height:200};photo.emit('mousedown',{clientX:330,clientY:220});document.emit('mousemove',{clientX:530,clientY:280});document.emit('mouseup');return photo}
eval(input.scenario);
"""


@unittest.skipUnless(NODE, 'Optional Node.js required for UI logic tests')
class CanvasPanelTests(unittest.TestCase):
    def run_js(self, scenario):
        html=PANEL.read_text(encoding='utf-8')
        script=re.search(r'<script>([\s\S]*?)</script>',html).group(1)
        process=subprocess.run([str(NODE),'-e',HARNESS],input=json.dumps({'html':html,'script':script,'scenario':scenario}),
                               encoding='utf-8',capture_output=True,timeout=15)
        self.assertEqual(process.returncode,0,process.stdout+process.stderr)

    def test_english_identity_and_no_remote_dependencies(self):
        html = PANEL.read_text(encoding='utf-8')
        self.assertIn('<html lang="en">', html)
        self.assertIn('<title>Architectural Modeling 3D Infinite Canvas</title>', html)
        self.assertNotRegex(html, r'[\u3400-\u9fff]')
        rendered = re.sub(r'<!--[\s\S]*?-->', '', html)
        self.assertNotIn('ArchJIA', rendered)
        self.assertIn('SPDX-License-Identifier: Apache-2.0', html)
        self.assertIn('Derived from the ArchJIA 0.8.0', html)
        self.assertNotIn('Codex', html)
        self.assertNotRegex(html, r'(?:src|href)=["\']https?://')
        self.assertIn('@media(max-width:700px)', html)
        self.assertIn('Native 3D edits are a separate step', html)

    def test_private_session_stays_in_header_and_missing_auth_does_not_fake_success(self):
        self.run_js(r"""
assert.equal(requests[0].url,'/api/state');
assert.equal(requests[0].headers.Authorization,'Bearer private-ui-test-token');
assert.ok(history.length);assert.equal(history[0][2],'/canvas');
ready();const imageRequest=last('GET','/api/image/source_a');assert.ok(imageRequest);
assert.ok(requests.every(r=>!r.url.includes('private-ui-test-token')));
assert.ok(!JSON.stringify(api.diagnostics()).includes('private-ui-test-token'));
reply(imageRequest,{},401);
assert.equal(api.diagnostics().authorized,false);assert.equal(ids.capture.disabled,true);
assert.match(ids.notice.textContent,/expired/);assert.ok(cleared.length);
""")

    def test_host_capture_is_honest_without_desktop_automation(self):
        self.run_js(r"""
ready();const count=requests.length;ids.capture.click();
assert.equal(requests.length,count);assert.match(ids.notice.textContent,/plugin/);
assert.match(ids.sourceBadge.textContent,/Host menu capture/);
assert.equal(last('POST','/api/capture'),undefined);
""")

    def test_reverse_drag_region_is_clamped_to_real_image_pixels(self):
        self.run_js(r"""
ready();beginRegion();
assert.deepEqual(copy(api.diagnostics().region),{x:250,y:100,width:500,height:150});
assert.match(ids.regionText.textContent,/500 × 150 px/);
assert.deepEqual(copy(api.coordinates.pixelRegion({x:1300,y:600},{x:-50,y:20},1000,500)),{x:0,y:20,width:1000,height:480});
ids.clearRegion.click();assert.equal(api.diagnostics().region,null);
""")

    def test_actual_selected_image_region_and_prompt_are_submitted_without_native_model_write(self):
        self.run_js(r"""
ready();beginRegion();ids.prompt.value='Change only the selected facade material';ids.prompt.emit('input');ids.submit.click();
const request=last('POST','/api/request');assert.ok(request);
assert.deepEqual(copy(request.body),{image_id:'source_a',prompt:'Change only the selected facade material',region:{x:250,y:100,width:500,height:150}});
assert.equal(api.diagnostics().mutation_pending,true);const count=requests.length;ids.submit.onclick();ids.capture.onclick();assert.equal(requests.length,count);
reply(request,{ok:true});
reply(last('GET','/api/state'),fixture(undefined,[{id:'job1',image_id:'source_a',prompt:'Change only the selected facade material',status:'pending_current_client',region:request.body.region}]));
assert.equal(api.diagnostics().request_count,1);assert.equal(api.diagnostics().region.width,500);
assert.match(ids.notice.textContent,/Task queued/);assert.equal(requests.some(r=>/apply|transform|run_script/.test(r.url)),false);
""")

    def test_polling_keeps_pan_zoom_and_existing_rectangle_when_result_card_arrives(self):
        self.run_js(r"""
ready();beginRegion();
ids.stage.emit('mousedown',{target:ids.stage,clientX:400,clientY:300});document.emit('mousemove',{clientX:490,clientY:340});document.emit('mouseup');
ids.stage.emit('wheel',{clientX:450,clientY:400,deltaY:-200});const before=copy(api.diagnostics());
state(fixture([{id:'source_a',width:1000,height:500,label:'Native viewport',x:0,y:0},{id:'result_b',width:1000,height:500,label:'Stone variation',x:490,y:0,parent_id:'source_a'}],
 [{id:'job1',image_id:'source_a',prompt:'stone',status:'completed',result_image_id:'result_b'}]));
const after=copy(api.diagnostics());assert.deepEqual(after.view,before.view);assert.deepEqual(after.region,before.region);
assert.equal(after.selected_image_id,'source_a');assert.equal(after.image_count,2);assert.ok(card('result_b'));assert.equal(ids.compare.disabled,false);
ids.compare.click();assert.equal(ids.compareOverlay.style.display,'block');
""")

    def test_card_drag_uses_world_coordinates_and_stale_poll_does_not_snap_it_back(self):
        self.run_js(r"""
ready();const head=card('source_a').children[0];const scale=api.diagnostics().view.scale;
head.emit('mousedown',{clientX:300,clientY:200});document.emit('mousemove',{clientX:420,clientY:260});document.emit('mouseup');
const request=last('POST','/api/layout');assert.ok(request);assert.equal(request.body.image_id,'source_a');
assert.ok(Math.abs(request.body.x-120/scale)<1e-9);assert.ok(Math.abs(request.body.y-60/scale)<1e-9);
const pos=[card('source_a').style.left,card('source_a').style.top];
state(fixture());assert.deepEqual([card('source_a').style.left,card('source_a').style.top],pos);
reply(request,{ok:true});state(fixture([{id:'source_a',width:1000,height:500,label:'Native viewport',x:request.body.x,y:request.body.y}]));
assert.deepEqual([card('source_a').style.left,card('source_a').style.top],pos);
""")

    def test_drop_and_clipboard_import_images_and_reject_unsafe_or_oversize_files(self):
        self.run_js(r"""
ready();const count=requests.length;
ids.stage.emit('drop',{dataTransfer:{files:[{type:'image/svg+xml',name:'bad.svg',size:20}]}});assert.equal(requests.length,count);
ids.stage.emit('drop',{dataTransfer:{files:[{type:'image/png',name:'large.png',size:17*1024*1024}]}});assert.equal(requests.length,count);
const event=document.emit('paste',{target:ids.stage,clipboardData:{items:[{kind:'file',type:'image/png',getAsFile(){return {type:'image/png',name:'Clipboard.png',size:200}}}]}});
assert.equal(event.prevented,true);const imported=last('POST','/api/import');assert.equal(imported.body.label,'Clipboard.png');assert.match(imported.body.data_url,/^data:image\/png;base64,/);
reply(imported,{ok:true});reply(last('GET','/api/state'),fixture());
const drop=ids.stage.emit('drop',{dataTransfer:{files:[{type:'image/jpeg',name:'Facade.jpg',size:200,data_url:'data:image/jpeg;base64,ZmFrZQ=='}]}});
assert.equal(drop.prevented,true);assert.equal(last('POST','/api/import').body.label,'Facade.jpg');
""")

    def test_protection_clamps_and_survives_polling_and_card_changes(self):
        self.run_js(r"""
const f=fixture([{id:'source_a',width:1000,height:500},{id:'other',width:900,height:500}]);
ready(f);ids.history.children[0].children[0].click();
const photo=beginRegion();ids.protectMode.click();
photo.emit('mousedown',{clientX:390,clientY:250});
document.emit('mousemove',{clientX:560,clientY:290});document.emit('mouseup');
const guard={x:400,y:175,width:350,height:75};
assert.deepEqual(copy(api.diagnostics().protected_regions),[guard]);
ids.keep.value='Existing columns';ids.check.value='Two bays';ids.prompt.value='Shade';ids.prompt.emit('input');
state(f);ids.history.children[1].children[0].click();
assert.equal(api.diagnostics().protected_regions.length,0);assert.equal(ids.keep.value,'');
ids.history.children[0].children[0].click();ids.submit.click();
const body=last('POST','/api/request').body;assert.equal(body.keep,'Existing columns');
assert.equal(body.check,'Two bays');assert.deepEqual(copy(body.protected_regions),[guard]);
ids.undoGuard.click();assert.equal(api.diagnostics().protected_regions.length,0);
""")

    def test_compare_siblings_branch_and_refine_keep_correct_parent_and_scope(self):
        self.run_js(r"""
const src={id:'source_a',width:1000,height:500};
const f=fixture([src,{...src,id:'a',parent_id:src.id},{...src,id:'b',parent_id:src.id},
 {...src,id:'unrelated'}],['a','b'].map(id=>({id:'job_'+id,image_id:src.id,result_image_id:id,
 prompt:id,region:{x:20,y:1,width:600,height:300},keep:'trees',check:'2 bays',
 protected_regions:[{x:45,y:40,width:50,height:50}],status:'completed'})));
ready(f);for(const item of f.images)reply(last('GET','/api/image/'+item.id),{});
ids.history.children[0].children[0].click();ids.compare.click();
assert.equal(ids.proposal.children.length,2);assert.equal(ids.proposal.value,'b');
ids.baseline.value='a';ids.baseline.onchange();
ids.wipeToggle.click();assert.equal(ids.pairPane.className,'hidden');
ids.branch.click();assert.equal(api.diagnostics().selected_image_id,src.id);
assert.equal(ids.prompt.value,'b');assert.equal(ids.keep.value,'trees');assert.equal(api.diagnostics().protected_regions.length,1);
ids.compare.click();ids.iterate.click();
assert.equal(api.diagnostics().selected_image_id,'b');assert.equal(ids.prompt.value,'');
assert.equal(ids.check.value,'2 bays');assert.equal(api.diagnostics().region.width,600);
assert.equal(requests.filter(r=>r.method==='POST').length,0);
""")

    def test_network_error_does_not_invent_completed_job_or_replay_a_post(self):
        self.run_js(r"""
ready();ids.prompt.value='stone';ids.prompt.emit('input');ids.submit.click();
const submitted=last('POST','/api/request'),count=requests.length;submitted.onerror();
assert.equal(requests.length,count);assert.equal(api.diagnostics().request_count,0);assert.match(ids.notice.textContent,/outcome is uncertain/);
assert.equal(ids.tasks.children.length,0);
""")


if __name__=='__main__':unittest.main()
