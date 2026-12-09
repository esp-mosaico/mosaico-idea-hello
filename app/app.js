/* Full browser reference: authored native layout, simulated device state. */
'use strict';
const UI_ROOT = '../components/app_factory/ui/';
const device = document.querySelector('#device');
const routeNames = {home:'首页',camera:'相机',interact:'多功能体验',help:'遇到问题',eeprom:'模块识别修复',keys:'按键测试',storage:'存储空间',files:'设备文件',community:'加入社群',audio:'音频测试'};
Object.assign(routeNames,{settings:'设置',sleep:'息屏测试'});
const pages = {settings:'settings_page',sleep:'sleep_page',home:'home',camera:'camera_page',interact:'interact_page',help:'help_page',eeprom:'eeprom_page',keys:'keys_page',storage:'storage_page',files:'nand_page',community:'community_page',audio:'audio_page'};
// This is the original factory project's complete EEPROM template table.
const profiles = [
 {id:'camera',label:'摄像头模块',original:'Camera Board',type:0x07,slot:0},
 {id:'button-led',label:'按键灯模块',original:'Button LED Board',type:0x14,slot:null},
 {id:'sensor',label:'传感器模块',original:'Sensor Board',type:0x08,slot:null},
 {id:'tof',label:'TOF 测距模块',original:'TOF Board',type:0x10,slot:null},
 {id:'matrix',label:'点阵 LED 模块',original:'Matrix LED Board',type:0x11,slot:null},
 {id:'thermal',label:'热成像模块',original:'Thermal Board',type:0x12,slot:null},
 {id:'relay',label:'继电器模块',original:'Relay Board',type:0x13,slot:null},
 {id:'io-test',label:'IO 测试模块',original:'IO Test Board',type:0x15,slot:null},
 {id:'interact',label:'交互模块',original:'Interaction Board',type:0x16,slot:1}
];
const profileDisplayOrder = [0,8,1,2,3,4,5,6,7];
const files = {
 '/nand':[{name:'logs',directory:true,size:0},{name:'device.txt',directory:false,size:128},{name:'capture.bin',directory:false,size:4096}],
 '/nand/logs':[{name:'boot.log',directory:false,size:64}]
};
const bindings = new Map(), named = new Map(), roots = new Map();
const timers = new Map();
let scene, nodes = [], picker, dialog, toastNode, repairView, cameraDemo;
let copyCatalog = {}, language = new URLSearchParams(location.search).get("lang") === "en" ? "en" : "zh";
const initialState = () => ({route:'home',history:[],question:1,modules:{camera:'ready',interact:'ready'},leds:0,left:false,right:false,pir:false,light:42,ai:false,boot:false,io:'alternate',guide:1,guideArmed:0,flash:false,flip:false,cameraCheck:false,cameraMode:0,cameraColor:0,cameraTools:false,ir:'发送红外',path:'/nand',storageFault:false,imu:{available:true,x:0,y:0},haptics:true,audio:{operation:0,last:0,recorded:false,level:0},profile:0,slot:0,repairPresent:true,busy:false,repairWriting:false,repairStatus:'选择模块，确认后再操作',confirm:null,picker:false,repairs:{}});
let state = initialState();
const preferences={brightness:80,volume:100,eco:false};
let sleepStarted=0, consumedKey='';
const n = value => typeof value === 'object' ? value.default : value;
const text = (key, value) => { const e = bindings.get(key); if(e) e.textContent = value; const alternate=bindings.get(key+'_oled');if(alternate)alternate.textContent=value; };
const visible = (key, value) => { const e = bindings.get(key); if(e) e.hidden = !value; };
function position(key,x,y) { const e=named.get(key); if(e) {e.style.left=x+'px';e.style.top=y+'px';} }
function size(key,width,height) { const e=named.get(key);if(e){if(width!==null)e.style.width=width+'px';if(height!==undefined)e.style.height=height+'px';} }
function later(key, callback, delay) { clearTimeout(timers.get(key));timers.set(key,setTimeout(()=>{timers.delete(key);callback();},delay)); }
function showToast(message) { toastNode.textContent=message;toastNode.hidden=false;later('toast',()=>toastNode.hidden=true,2100); }
function formatBytes(bytes) { if(bytes<1024)return bytes+' B';if(bytes<1048576)return(bytes/1024).toFixed(1)+' KB';return(bytes/1048576).toFixed(1)+' MB'; }
function previewColor(value) { const normal=value && typeof value==='object' ? scene.themes?.[value.theme]?.default : value;return preferences.eco?({'#F4F4F2':'#181818','#FF6439':'#291B16','#E5E5E1':'#282828','#FAE5DA':'#38281F'}[normal]||normal):normal; }
function makeNode(obj,index) {
 const el=document.createElement(obj.type==='button'?'button':obj.type==='image'?'img':'div');
 el.className='gsp-node'+(obj.type==='label'?' gsp-label':obj.type==='image'?' gsp-image':'');
 el.dataset.object=index;
 Object.assign(el.style,{left:n(obj.x||0)+'px',top:n(obj.y||0)+'px',width:n(obj.w||0)+'px',height:n(obj.h||0)+'px'});
 if(obj.hidden)el.hidden=true;
 if(/^led_state_[0-3]$/.test(obj.bind||"")){el.style.left="75px";el.style.width="26px";}
 if(obj.type==="label"&&obj.text==="刷新"&&n(obj.w)===48)el.style.width="60px";
 if(obj.type==="button"&&obj.callback==="nand_refresh"&&n(obj.w)===88){el.style.left="310px";el.style.width="104px";}
 if(obj.callback){el.dataset.action=obj.callback;el.classList.add('gsp-action');if(el.tagName==='BUTTON')el.setAttribute('aria-label',obj.callback);}
 if(obj.bind){bindings.set(obj.bind,el);el.dataset.bind=obj.bind;}if(obj.name){named.set(obj.name,el);el.dataset.name=obj.name;}
 if(obj.type==='layer'&&obj.parent===-1){el.classList.add('gsp-page');roots.set(obj.name||obj.bind,el);}
 if(obj.bg_color||obj.border_color){const p=document.createElement('div');p.className='gsp-paint';p.style.background=previewColor(obj.bg_color)||'transparent';p.style.borderRadius=(obj.radius||0)+'px';if(obj.border_width)p.style.border=obj.border_width+'px solid '+obj.border_color;p.style.opacity=(n(obj.opacity===undefined?255:obj.opacity)/255);el.append(p);}
 if(obj.type==='button'){Object.assign(el.style,{padding:'0',border:'0',background:'none',color:'inherit'});}
 if(obj.type==='label'){
  el.textContent=obj.text||'';el.style.fontSize=(obj.font_size||18)+'px';el.style.fontWeight=(obj.font||'').includes('Bold')?'700':'400';if((obj.font||'').includes('MosaicoModules'))el.style.fontFamily='MosaicoModules';el.style.color=obj.fg_color||'#f3f3f3';el.style.justifyContent=obj.text_align==='center'?'center':obj.text_align==='right'?'flex-end':'flex-start';el.style.textAlign=obj.text_align||'left';
  if((obj.text||'').includes('\n'))el.style.alignItems='flex-start';
 }
 if(obj.type==='image'){el.src=UI_ROOT+obj.image;el.alt='';}
 if(obj.name==='home_focus'){
  const art=document.createElement('div');art.className='focus-art';art.innerHTML='<i class="focus-ring"></i><i class="focus-glass"></i>';el.hidden=true;el.afterArt=art;Object.assign(art.style,{left:n(obj.x)+'px',top:n(obj.y)+'px'});
 }
 if(obj.image?.includes('touch_pad_active'))el.classList.add('touch-feedback');
 if(obj.name?.startsWith('home_led_')){const paint=el.querySelector('.gsp-paint');if(paint)paint.style.opacity='1';el.classList.add('pulse-led');el.style.animationDelay=(+obj.name.slice(-1)*.16)+'s';}
 if(obj.name?.startsWith('touch_')&&obj.name.endsWith('_feedback'))el.hidden=true;
 return el;
}
function buildScene() {
 for(const obj of scene.objects){if(obj.text==='仅支持摄像头和交互模块。')obj.text='先检查接口和插入位置。';if(obj.text==='烧写对应的 EEPROM 后自动校验。')obj.text='仍未识别，可选择原有模块模板修复。';if(obj.text==='修复模块识别')obj.text='打开修复工具';}
 device.innerHTML='';
 const excluded = new Set();
 scene.objects.forEach((o,i)=>{if(o.template||['file_page','confirm_dialog'].includes(o.name)||o.name==='page_cover')excluded.add(i);});
 function omitted(i){for(let p=i;p>=0;p=scene.objects[p].parent)if(excluded.has(p))return true;return false;}
 scene.objects.forEach((o,i)=>{if(!omitted(i))nodes[i]=makeNode(o,i);});
 scene.objects.forEach((o,i)=>{const el=nodes[i];if(!el)return;const parent=o.parent<0?device:nodes[o.parent];if(!parent)return;parent.append(el);if(el.afterArt)parent.append(el.afterArt);});
 const camera=bindings.get('camera_canvas');camera.hidden=true;
 cameraDemo=document.createElement('div');cameraDemo.className='camera-demo gsp-node';Object.assign(cameraDemo.style,{left:camera.style.left,top:camera.style.top,width:camera.style.width,height:camera.style.height});cameraDemo.innerHTML='<div class="scene"><div class="test-card"></div></div><span class="sim-label">演示画面</span><i class="reticle"></i>';camera.parentNode.insertBefore(cameraDemo,camera.nextSibling);
 const list=named.get('file_list');list.classList.add('web-file-list');list.setAttribute('aria-label','只读文件信息');
 const old=roots.get('eeprom_page');old.innerHTML='';
 repairView=document.createElement('div');repairView.className='repair-page';repairView.innerHTML=`<button class="round-button" data-action="back" aria-label="返回" style="position:absolute;left:12px;top:12px">←</button><h2 style="position:absolute;left:84px;top:21px;margin:0;font-size:26px">模块识别修复</h2><button class="round-button" data-action="detail_help" aria-label="遇到问题" style="position:absolute;right:16px;top:12px;background:none">?</button><div class="caption">选择模块，再核对插入的接口</div><button class="repair-choice" data-action="repair_choose"><span><span class="choice-label"></span><div class="choice-count">全部 9 种原有模块模板</div></span><span class="chevron">⌄</span></button><div class="slot-caption">模块实际插在哪一侧？</div><button class="slot-choice left" data-action="repair_slot_left">← 左侧接口</button><button class="slot-choice right" data-action="repair_slot_right">右侧接口 →</button><div class="repair-status" role="status"></div><div class="repair-hint"></div><button class="repair-read" data-action="eeprom_read">读取信息</button><button class="repair-write" data-action="eeprom_write">烧写并校验</button>`;old.append(repairView);
 picker=document.createElement('div');picker.className='profile-picker';picker.hidden=true;picker.innerHTML='<div class="picker-head"><button class="round-button" data-action="picker_back" aria-label="返回模块修复">←</button><h2>选择模块</h2></div><div class="profile-options" role="listbox" aria-label="全部已支持模块"></div>';device.append(picker);
 const options=picker.querySelector('.profile-options');profileDisplayOrder.forEach(index=>{const profile=profiles[index];const b=document.createElement('button');b.className='profile-option';b.dataset.profile=index;b.setAttribute('role','option');b.innerHTML='<i class="module-symbol" aria-hidden="true"><b class="symbol-base"></b><b class="symbol-accent"></b></i><span class="profile-name"></span><small></small>';b.querySelector('.symbol-base').textContent=String.fromCharCode(65+index);b.querySelector('.symbol-accent').textContent=String.fromCharCode(97+index);b.querySelector('.profile-name').textContent=profile.label;b.lastElementChild.textContent=profile.slot===0?'左侧接口':profile.slot===1?'右侧接口':'选择实际接口';options.append(b);});
 dialog=document.createElement('div');dialog.className='web-dialog';dialog.hidden=true;dialog.setAttribute('role','dialog');dialog.setAttribute('aria-modal','true');dialog.innerHTML='<div class="dialog-card"><h2>确认烧写？</h2><p></p><div class="dialog-actions"><button data-action="confirm_cancel">取消</button><button class="primary" data-action="confirm_eeprom">确认烧写</button></div></div>';device.append(dialog);
 toastNode=document.createElement('div');toastNode.className='web-toast';toastNode.hidden=true;toastNode.setAttribute('role','status');device.append(toastNode);
}
function navigate(route,push=true) {
 if(state.route==='audio'&&route!=='audio')stopAudio(true);
 if(!pages[route])return;
 if(state.busy){showToast('操作进行中，请稍候');return;}
 if(route===state.route)return;
 if(route!=='camera'){clearTimeout(timers.get('camera-check'));timers.delete('camera-check');state.cameraCheck=false;}
 if(push)state.history.push(state.route);
 if(route==='camera')state.cameraMode=1;
 state.cameraTools=false;state.route=route;state.confirm=null;state.picker=false;toastNode.hidden=true;if(route==='sleep')sleepStarted=Date.now();
 render();const page=roots.get(pages[route]);page.classList.remove('enter');void page.offsetWidth;page.classList.add('enter');
 location.hash=route;
}
function back() {
 if(state.cameraTools){state.cameraTools=false;render();return;}
 if(state.busy){showToast('正在操作，请勿拔出模块');return;}
 if(state.confirm){state.confirm=null;render();return;}
 if(state.picker){state.picker=false;render();return;}
 if(state.route==='files'&&state.path!=='/nand'){state.path='/nand';renderFiles();return;}
 navigate(state.history.pop()||'home',false);
}
function openHelp(){state.question=['camera','interact','eeprom'].includes(state.route)?1:state.route==='keys'?2:['storage','files'].includes(state.route)?3:state.question;navigate('help');}
function renderFiles(){
 const list=named.get('file_list');list.innerHTML='';const entries=state.storageFault?[]:files[state.path]||[];
 text('nand_path',state.path);text('nand_status',state.storageFault?'':entries.length+' 项');visible('file_empty',entries.length===0);text('file_empty_message',state.storageFault?'暂时无法读取文件':'暂无文件');
 entries.forEach((f,i)=>{const row=document.createElement(f.directory?'button':'div');row.className='web-file-row '+(f.directory?'folder':'file');if(f.directory){row.dataset.folder=f.name;Object.assign(row.style,{width:'100%',border:'0',textAlign:'left',fontFamily:'inherit'});row.setAttribute('aria-label','进入文件夹 '+f.name);}row.innerHTML='<span class="order"></span><div class="filename"></div><div class="meta"></div>';row.querySelector('.order').textContent=String(i+1).padStart(2,'0');row.querySelector('.filename').textContent=f.name;row.querySelector('.meta').textContent=f.directory?'文件夹 · 点按查看':'文件 · '+formatBytes(f.size);list.append(row);});
}
function renderRepair(){
 const p=profiles[state.profile];repairView.querySelector('.choice-label').textContent=p.label;
 for(const side of [0,1]){const b=repairView.querySelector(side===0?'.slot-choice.left':'.slot-choice.right');b.classList.toggle('selected',state.slot===side);b.disabled=state.busy||(p.slot!==null&&p.slot!==side);}
 repairView.querySelector('.repair-choice').disabled=state.busy;
 repairView.querySelector('.repair-status').textContent=state.repairStatus;
 repairView.querySelector('.repair-hint').textContent=state.busy?(state.repairWriting?'正在烧写，请勿拔出模块':'正在读取，请稍候'):state.slot===null?'请先选择模块实际插入的接口':p.slot===null?'将操作所选'+(state.slot===0?'左侧':'右侧')+'接口的模块':'请将'+p.label+'插在'+(state.slot===0?'左侧':'右侧')+'接口';
 repairView.querySelector('.repair-read').disabled=state.busy||state.slot===null;repairView.querySelector('.repair-write').disabled=state.busy||state.slot===null;
 picker.hidden=!state.picker;picker.querySelectorAll('[data-profile]').forEach(b=>{const selected=+b.dataset.profile===state.profile;b.classList.toggle('selected',selected);b.setAttribute('aria-selected',selected);});
 dialog.hidden=!state.confirm||state.confirm.kind==='vibe';if(state.confirm&&state.confirm.kind!=='vibe'){const c=state.confirm;dialog.querySelector('p').textContent=profiles[c.profile].label+' · '+(c.slot===0?'左侧接口':'右侧接口')+'\n将覆盖此接口模块的 EEPROM 识别信息，完成后读回校验。';}
}
function render(){
 visible('vibe_help_dialog',state.confirm?.kind==='vibe');
 renderSystem();
 for(const [route,name] of Object.entries(pages)){const page=roots.get(name);if(page)page.hidden=route!==state.route;}
 document.querySelector('#route-name').textContent=routeNames[state.route];
 for(const kind of ['camera','interact']){const status=state.modules[kind];text('home_'+kind+'_state',status==='ready'?'· 已识别':status==='recognizing'?'· 识别中':status==='error'?'· 识别失败':'· 待接入');visible(kind+'_content',status==='ready');visible(kind+'_missing',status!=='ready');text(kind+'_waiting',status==='error'?'识别失败，请到「遇到问题」修复':status==='recognizing'?'正在连接'+(kind==='camera'?'摄像头':'交互模块')+'…':'插入后自动识别');}
 for(let i=0;i<6;i++){const on=!!(state.leds&(1<<i));visible('led_'+i,on);text('led_state_'+i,i<4?(on?'开':'关'):'灯'+i+' '+(on?'开':'关'));}
 visible('key_l_active',state.left);visible('key_l_idle',!state.left);visible('key_r_active',state.right);visible('key_r_idle',!state.right);visible('pir_active',state.pir);visible('pir_idle',!state.pir);
 for(const side of ['left','right']){const el=named.get('touch_'+side+'_feedback');if(el){el.hidden=false;const paint=el.querySelector('.gsp-paint');if(paint)paint.style.opacity='0';}}
 text('light',state.light+'%');size('interact_light_progress',Math.max(1,state.light));
 text('interact_guide_copy',state.guide===1?'先试一下灯光开关':state.guide===2?'再摸一下子板的触摸区':'体验完成，继续探索');text('interact_guide_badge',state.guide===1?'1':'2');text('interact_guide_count',state.guide===1?'1 / 2':'2 / 2');visible('interact_guide_complete',state.guide===3);text('ir_status',state.ir);
 text('button_ai',state.ai?'已按下':'未按下');text('button_boot',state.boot?'已按下':'未按下');visible('button_ai_active',state.ai);visible('button_boot_active',state.boot);
 for(let i=0;i<6;i++){visible('io_left_'+i,state.io==='high'||(state.io==='alternate'&&i%2===0));visible('io_right_'+i,state.io==='high'||(state.io==='alternate'&&i%2===1));}
 renderCameraVision();
 text('camera_flash_label',state.flash?'补光开':'补光');text('camera_tools_flash_label',state.flash?'补光开':'补光');visible('camera_flash_active',state.flash);visible('camera_tools_flash_active',state.flash);visible('camera_tools',state.route==='camera'&&state.cameraTools);
 for(const key of ['usb_connected','usb_disconnected']){const node=bindings.get(key);if(node)node.style.visibility=state.route==='camera'?'hidden':'';}
 cameraDemo.querySelector('.scene').classList.toggle('flash',state.flash);cameraDemo.querySelector('.scene').classList.toggle('flip',state.flip);
 text('storage_used',state.storageFault?'--':'128.0 MB');text('storage_free',state.storageFault?'--':'384.0 MB');text('storage_status',state.storageFault?'存储暂不可用，请稍后刷新':'总容量 512.0 MB');size('storage_progress',state.storageFault?1:96);
 renderImu();renderAudio();renderFiles();renderRepair();
 document.querySelectorAll('[data-hold]').forEach(b=>{b.classList.toggle('held',!!state[b.dataset.hold]);b.setAttribute('aria-pressed',!!state[b.dataset.hold]);if(['left','right'].includes(b.dataset.hold))b.disabled=state.modules.interact!=='ready';});
}
function repair(write){
 if(state.busy||state.slot===null)return;
 const target={profile:state.profile,slot:state.slot};state.busy=true;state.repairWriting=write;state.repairStatus=write?'正在烧写并校验…':'正在读取识别信息…';render();
 later('repair',()=>{state.busy=false;const profile=profiles[target.profile];const fixedMissing=(profile.id==='camera'||profile.id==='interact')&&state.modules[profile.id]==='missing';if(!state.repairPresent||fixedMissing){state.repairStatus='操作失败，请检查对应接口';render();return;}
  if(write){state.repairs[target.slot]=target.profile;state.repairStatus='烧写完成，校验通过';const id=profiles[target.profile].id;if(id==='camera'||id==='interact'){state.modules[id]='ready';document.querySelector(`[data-module="${id}"]`).value='ready';}}
  else state.repairStatus='读取成功';render();},write?1400:650);
}
function act(action){
 if(state.haptics&&navigator.vibrate)navigator.vibrate(10);
 if(state.busy){showToast('操作进行中，请稍候');return;}
 if(state.confirm?.kind==='vibe'){if(action==='vibe_help_close'||action==='back'){state.confirm=null;render();}return;}
 if(state.confirm){if(action==='confirm_cancel'||action==='back'){state.confirm=null;renderRepair();}else if(action==='confirm_eeprom'){const c=state.confirm;if(c.profile!==state.profile||c.slot!==state.slot){state.confirm=null;showToast('模块或接口已变更，请重新确认');render();return;}state.confirm=null;repair(true);}return;}
 if(action==='faq_vibe_open'&&state.route==='help'){state.confirm={kind:'vibe'};render();return;}
 if(action==='back'){back();return;}
 if(action==='sleep_wake'){navigate('home',false);return;}
 if(action==='setting_sleep'){navigate('sleep',false);return;}
 if(action==='setting_eco'){preferences.eco=!preferences.eco;render();return;}
 if(/^setting_(brightness|volume)_(up|down)$/.test(action)){const [,key,direction]=action.match(/^setting_(brightness|volume)_(up|down)$/);const current=key==='brightness'&&preferences.eco?Math.min(30,preferences.brightness):preferences[key];preferences[key]=Math.max(key==='brightness'?10:0,Math.min(key==='brightness'&&preferences.eco?30:100,current+(direction==='up'?10:-10)));render();return;}
 if(action==='imu_center'&&state.imu.available){state.imu.x=state.imu.y=0;document.querySelector('#imu-x').value=0;document.querySelector('#imu-y').value=0;renderImu();showToast('已归中，请倾斜设备试试');return;}
 if(action==='detail_help'){openHelp();return;}
 const links={home_camera:'camera',home_interact:'interact',home_help:'help',home_community:'community',help_settings:'settings',faq_module_open:'eeprom',faq_keys_open:'keys',faq_storage_open:'storage',faq_audio_open:'audio',storage_files:'files'};
 if(links[action]){navigate(links[action]);return;}
 if(action==='audio_tone'||action==='audio_record'||action==='audio_play'){startAudio(action==='audio_tone'?1:action==='audio_record'?2:3);return;}
 if(/^led_[0-5]$/.test(action)&&state.modules.interact==='ready'){state.leds^=1<<+action.slice(-1);if(state.guide===1){state.guide=2;state.guideArmed=(state.left?0:1)|(state.right?0:2);}render();return;}
 if(action==='ir_send'&&state.modules.interact==='ready'){state.ir='已发送';render();later('ir',()=>{state.ir='发送红外';render();},1450);return;}
 if(action==='camera_tools_ignore')return;
 if(state.route==='camera'&&action==='camera_tools_open'){state.cameraTools=true;render();named.get('camera_tools_panel')?.animate([{transform:'translateY(224px)'},{transform:'translateY(0)'}],{duration:180,easing:'ease-out'});return;}
 if(['camera_tools_close','camera_tools_dismiss'].includes(action)){state.cameraTools=false;render();return;}
 if(['camera_flash','camera_tools_flash'].includes(action)&&state.modules.camera==='ready'){state.flash=!state.flash;render();return;}
 if(state.route==='camera'&&action==='camera_detection_exit'){state.cameraMode=0;render();return;}
 if(state.route==='camera'&&state.modules.camera==='ready'&&action==='camera_mode_motion'){state.cameraMode=1;render();return;}
 if(state.route==='camera'&&state.modules.camera==='ready'&&action.startsWith('camera_color_')){state.cameraMode=2;state.cameraColor={red:0,green:1,blue:2}[action.slice(13)];render();return;}
 if(action==='camera_flip'&&state.modules.camera==='ready'){state.cameraTools=false;state.flip=!state.flip;render();return;}
 if(action==='camera_capture'&&state.modules.camera==='ready'&&!state.cameraCheck){state.cameraTools=false;state.cameraCheck=true;render();showToast('正在检查画面…');later('camera-check',()=>{state.cameraCheck=false;showToast(state.modules.camera==='ready'?'已收到演示画面':'暂时无法读取画面');},450);return;}
 if(action==='nand_refresh'){renderFiles();showToast(state.storageFault?'读取失败，可重试':'已刷新');return;}
 if(action==='nand_up'){if(state.path!=='/nand'){state.path='/nand';renderFiles();}else showToast('已经在根目录');return;}
 if(action==='repair_choose'){toastNode.hidden=true;state.picker=true;renderRepair();return;}
 if(action==='picker_back'){state.picker=false;renderRepair();return;}
 if(action==='repair_slot_left'||action==='repair_slot_right'){const slot=action.endsWith('left')?0:1;if(profiles[state.profile].slot===null||profiles[state.profile].slot===slot){state.slot=slot;state.repairStatus='接口已选择，可读取或烧写';renderRepair();}return;}
 if(action==='eeprom_read'){repair(false);return;}
 if(action==='eeprom_write'&&state.slot!==null){state.confirm={profile:state.profile,slot:state.slot};renderRepair();}
}
device.addEventListener('click',event=>{
 const profile=event.target.closest('[data-profile]');if(profile&&!state.busy){state.profile=+profile.dataset.profile;state.slot=profiles[state.profile].slot;state.repairStatus='选择模块，确认接口后再操作';state.picker=false;render();return;}
 const folder=event.target.closest('[data-folder]');if(folder&&state.route==='files'&&!state.confirm){state.path='/nand/'+folder.dataset.folder;renderFiles();return;}
 const button=event.target.closest('[data-action]');if(button)act(button.dataset.action);
});
function physical(key,down){
 if(['left','right'].includes(key)&&state.modules.interact!=='ready')down=false;
 const before=state[key];state[key]=down;
 if((key==='ai'||key==='boot')&&down&&!before){feedbackKey(key,state.busy?'操作中，请稍候':key==='boot'?'BOOT · 打开设置':state.route==='sleep'?'AI · 唤醒屏幕':state.route==='home'?'AI · 进入息屏':'AI · 返回主页');if(state.route==='sleep'){consumedKey=key;navigate(key==='boot'?'settings':'home',false);}}
 if((key==='ai'||key==='boot')&&!down&&before){if(consumedKey===key)consumedKey='';else if(!state.busy){state.history=[];navigate(key==='boot'?'settings':state.route==='home'?'sleep':'home',false);}}
 if(['left','right'].includes(key)&&state.guide===2){const bit=key==='left'?1:2;if(!down)state.guideArmed|=bit;if(down&&!before&&(state.guideArmed&bit)&&state.route==='interact')state.guide=3;}
 render();
}
document.querySelectorAll('[data-hold]').forEach(button=>{
 const key=button.dataset.hold;
 button.addEventListener('pointerdown',e=>{if(button.disabled)return;e.preventDefault();button.setPointerCapture(e.pointerId);physical(key,true);});
 for(const event of ['pointerup','pointercancel','lostpointercapture'])button.addEventListener(event,()=>physical(key,false));
 button.addEventListener('keydown',e=>{if([' ','Enter'].includes(e.key)&&!e.repeat){e.preventDefault();physical(key,true);}});button.addEventListener('keyup',e=>{if([' ','Enter'].includes(e.key)){e.preventDefault();physical(key,false);}});
});
window.addEventListener('blur',()=>{for(const key of ['left','right','ai','boot'])state[key]=false;if(scene)render();});
document.querySelectorAll('[data-module]').forEach(select=>select.addEventListener('change',()=>{
 const kind=select.dataset.module;clearTimeout(timers.get('module-'+kind));const value=select.value;
 state.modules[kind]=value==='ready'?'recognizing':value;
 if(kind==='interact'&&value!=='ready'){state.left=false;state.right=false;state.leds=0;if(state.guide===2)state.guideArmed=3;}
 render();if(value==='ready')later('module-'+kind,()=>{state.modules[kind]='ready';render();},720);
}));
document.querySelector('#pir-input').addEventListener('change',e=>{state.pir=e.target.checked;render();});
document.querySelector('#light-input').addEventListener('input',e=>{state.light=+e.target.value;document.querySelector('#light-readout').textContent=state.light+'%';render();});
document.querySelector('#io-input').addEventListener('change',e=>{state.io=e.target.value;render();});
document.querySelector('#storage-fault').addEventListener('change',e=>{state.storageFault=e.target.checked;render();});
document.querySelector('#repair-present').addEventListener('change',e=>{state.repairPresent=e.target.checked;});
document.querySelectorAll('[data-jump]').forEach(button=>button.addEventListener('click',()=>navigate(button.dataset.jump)));
document.querySelector('#reset').addEventListener('click',()=>{stopAudio(true);for(const t of timers.values())clearTimeout(t);timers.clear();state=initialState();document.querySelectorAll('[data-module]').forEach(s=>s.value='ready');document.querySelectorAll('[data-hold]').forEach(b=>b.classList.remove('held'));document.querySelector('#pir-input').checked=false;document.querySelector('#storage-fault').checked=false;document.querySelector('#repair-present').checked=true;document.querySelector('#light-input').value=42;document.querySelector('#light-readout').textContent='42%';document.querySelector('#io-input').value='alternate';toastNode.hidden=true;render();location.hash='home';});
window.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();back();}});
function resize(){const wrap=document.querySelector('.device-wrap');device.style.setProperty('--scale',wrap.clientWidth/480);}
new ResizeObserver(resize).observe(document.querySelector('.device-wrap'));
window.mosaicoPreview=Object.freeze({get state(){return structuredClone(state);},get supportedProfiles(){return structuredClone(profileDisplayOrder.map(index=>profiles[index]));}});
Promise.all([fetch(UI_ROOT+"main.json").then(r=>{if(!r.ok)throw Error("Scene load failed");return r.json();}), fetch(UI_ROOT+"locales/strings.json").then(r=>{if(!r.ok)throw Error("Locale load failed");return r.json();})]).then(([data,catalog])=>{copyCatalog=catalog;scene=data;buildScene();installPreviewLocale();render();localizeDevice();resize();location.hash="home";document.body.dataset.ready="true";}).catch(error=>{device.innerHTML='<div id="loading">界面载入失败，请刷新重试</div>';console.error(error);});

window.addEventListener('hashchange',()=>{const route=location.hash.slice(1);if(!scene||!pages[route]||route===state.route)return;if(state.busy){history.replaceState(null,'','#'+state.route);showToast('操作进行中，请稍候');return;}const index=state.history.lastIndexOf(route);if(index>=0)state.history=state.history.slice(0,index);else state.history.push(state.route);if(state.route==='audio'&&route!=='audio')stopAudio(true);state.cameraTools=false;state.route=route;state.confirm=null;state.picker=false;render();});

// Preview-only system-language fixture. Device firmware reads Vibe Mode NVS.
const localizedText = new WeakMap(), localizedAttributes = new WeakMap();
function escapeLocalePattern(value){return value.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');}
function translatePreviewCopy(source){
 if(copyCatalog[source])return copyCatalog[source];
 for(const [pattern,english] of Object.entries(copyCatalog)){
  if(!/%[su]/.test(pattern))continue;
  const expression=pattern.split(/(%s|%u)/).map(part=>part==='%s'?'([\\s\\S]*?)':part==='%u'?'(\\d+)':escapeLocalePattern(part)).join('');
  const match=source.match(new RegExp('^'+expression+'$'));
  if(match){let i=1;return english.replace(/%[su]/g,()=>translatePreviewCopy(match[i++]));}
 }
 return source;
}
function localizeDevice(){
 document.title=language==='en'?'Hello Mosaico':'你好，Mosaico';
 device.lang=language==='en'?'en':'zh-CN';
 const walker=document.createTreeWalker(device,NodeFilter.SHOW_TEXT);
 for(let node=walker.nextNode();node;node=walker.nextNode()){
  if(node.parentElement?.closest('.filename'))continue;
  const prior=localizedText.get(node), source=prior&&node.data===prior.output?prior.source:node.data;
  const output=language==='en'?translatePreviewCopy(source):source;
  localizedText.set(node,{source,output});if(node.data!==output)node.data=output;
 }
 for(const element of device.querySelectorAll('[aria-label]')){
  const current=element.getAttribute('aria-label'), prior=localizedAttributes.get(element), source=prior&&current===prior.output?prior.source:current;
  const output=language==='en'?translatePreviewCopy(source):source;
  localizedAttributes.set(element,{source,output});if(current!==output)element.setAttribute('aria-label',output);
 }
 const qr=device.querySelector('img[data-community-qr]');
 if(qr){const src=language==='en'?UI_ROOT+'assets/community-qr-en-original.png':qr.dataset.communityQr;if(qr.getAttribute('src')!==src)qr.src=src;}
}
function installPreviewLocale(){
 const qr=[...device.querySelectorAll('img')].find(image=>image.getAttribute('src')?.endsWith('community_qr.png'));
 if(qr)qr.dataset.communityQr=qr.getAttribute('src');
 const input=document.querySelector('#language-input');input.value=language;
 input.addEventListener('change',()=>{language=input.value;const url=new URL(location.href);url.searchParams.set('lang',language);history.replaceState(null,'',url);localizeDevice();});
 new MutationObserver(localizeDevice).observe(device,{subtree:true,childList:true,characterData:true});
}

// Hardware audio is simulated by this reference. The firmware uses ES8311.
let audioInterval, toneContext, toneOscillator;
function stopAudio(clear=false){
 clearInterval(audioInterval);clearTimeout(timers.get('audio'));timers.delete('audio');
 if(toneOscillator){try{toneOscillator.stop();}catch{}toneOscillator=null;}
 if(clear)state.audio={operation:0,last:0,recorded:false,level:0};
 else {if(state.audio.operation===2)state.audio.recorded=false;state.audio.operation=0;state.audio.last=0;state.audio.level=0;}
 renderAudio();
}
function renderAudio(){
 const a=state.audio;if(!a)return;
 text('audio_tone_label',a.operation===1?'停止播放':'播放提示音');
 text('audio_record_label',a.operation===2?'停止录音':'录音 3 秒');
 text('audio_play_label',a.operation===3?'停止播放':'回放录音');
 visible('audio_play_disabled',!a.recorded||(a.operation!==0&&a.operation!==3));
 visible('audio_tone_disabled',!!a.operation&&a.operation!==1);visible('audio_record_disabled',!!a.operation&&a.operation!==2);
 text('audio_speaker_status',a.operation===1||a.last===1?'听到提示音了吗？':'听到声音即可');
 text('audio_level',a.level+'%');size('audio_level_bar',Math.max(1,a.level*396/100));
 text('audio_status',a.operation===2?'正在录音，请说话…':a.operation===3?'正在回放录音…':a.last===3?'听到自己的声音了吗？':a.recorded?'录音完成，点回放试听':'录音 3 秒，仅临时保留');
}
function startAudio(operation){
 const a=state.audio;if(a.operation===operation){stopAudio();return;}
 if(a.operation||operation===3&&!a.recorded)return;
 a.operation=operation;a.level=0;if(operation===2)a.recorded=false;
 if(operation===1){try{toneContext=toneContext||new AudioContext();toneContext.resume();const o=toneContext.createOscillator(),g=toneContext.createGain(),t=toneContext.currentTime;o.type='triangle';let at=0;for(const [hz,duration]of [[523,.18],[0,.05],[659,.18],[0,.05],[784,.18],[0,.05],[1047,.36],[0,.2]]){o.frequency.setValueAtTime(hz||523,t+at);g.gain.setValueAtTime(0,t+at);if(hz){g.gain.linearRampToValueAtTime(.22,t+at+.006);g.gain.linearRampToValueAtTime(.14,t+at+Math.max(.01,duration-.035));g.gain.linearRampToValueAtTime(0,t+at+duration);}at+=duration;}o.connect(g);g.connect(toneContext.destination);o.start();o.stop(t+1.25);o.onended=()=>{o.disconnect();g.disconnect();if(toneOscillator===o)toneOscillator=null;};toneOscillator=o;}catch{}}
 if(operation===2)audioInterval=setInterval(()=>{a.level=10+Math.round(70*Math.abs(Math.sin(performance.now()/320)));renderAudio();},90);
 renderAudio();later('audio',()=>{clearInterval(audioInterval);if(operation===2)a.recorded=true;a.operation=0;a.last=operation;a.level=0;renderAudio();},operation===1?1250:operation===3?3120:3000);
}

window.addEventListener('pagehide',()=>stopAudio(true));

function renderImu(){
 const i=state.imu;if(!i)return;
 visible('home_imu_ready',i.available);visible('home_imu_unavailable',!i.available);text('home_imu_status','错误');
 const length=Math.hypot(i.x,i.y),scale=length>1?17/length:17;
 position('home_imu_ball',Math.round(19+i.x*scale),Math.round(19+i.y*scale));
}
for(const axis of ['x','y'])document.querySelector('#imu-'+axis)?.addEventListener('input',e=>{state.imu[axis]=+e.target.value/100;renderImu();});
document.querySelector('#imu-ready')?.addEventListener('change',e=>{state.imu.available=e.target.checked;renderImu();});
document.querySelector('#haptic-input')?.addEventListener('change',e=>{state.haptics=e.target.checked;});

// These controls model the UI only. A browser cannot enter MCU light sleep.
function feedbackKey(key,copy){copy=copy.replace(/^(AI|BOOT) · /,'');if(copy==='操作中，请稍候')copy='请稍候';text('key_'+key+'_copy',copy);visible('key_'+key+'_feedback',true);later('key-'+key,()=>visible('key_'+key+'_feedback',false),750);}
function renderSystem(){
 if(!scene)return;
 for(const [key] of bindings)if(key.startsWith('oled_text_'))visible(key,preferences.eco);
 for(let i=0;i<nodes.length;i++){const obj=scene.objects[i];if(obj?.bg_color?.theme){const paint=nodes[i]?.querySelector(':scope > .gsp-paint');if(paint)paint.style.background=previewColor(obj.bg_color);}}
 for(const [key,on] of [['camera_art',!preferences.eco],['camera_eco_art',preferences.eco],['camera_arrow',!preferences.eco],['camera_eco_arrow',preferences.eco],['module_arrow',!preferences.eco],['module_eco_arrow',preferences.eco]])visible(key,on);
 for(const key of ['module_art','touch_art_left','touch_art_right','touch_active_art_left','touch_active_art_right']){const paint=named.get(key)?.querySelector(':scope > .gsp-paint');if(paint)paint.style.opacity=preferences.eco?(key==='module_art'?163:199)/255:0;}
 text('setting_brightness',(preferences.eco?Math.min(30,preferences.brightness):preferences.brightness)+'%');text('setting_volume',preferences.volume+'%');text('setting_eco_label',preferences.eco?'开':'关');text('setting_brightness_hint',preferences.eco?'上限 30% · OLED 省电':'10–100%');
 if(state.route==='sleep'){const t=Math.floor((Date.now()-sleepStarted)/1000);text('sleep_time',[Math.floor(t/3600),Math.floor(t/60)%60,t%60].map(n=>String(n).padStart(2,'0')).join(':'));text('sleep_mode','USB 供电 · 暗屏');text('sleep_detail','USB 连接时仅降低亮度');}
}
setInterval(()=>{if(state.route==='sleep')renderSystem();},1000);

function renderCameraVision(){
 const mode=state.cameraMode||0,color=state.cameraColor||0;
 const english=language==='en';
 for(const [tool,iconX,labelX] of english?[['motion',8,40],['red',32,50],['green',22,40],['blue',27,45]]:[['motion',22,54],['red',38,56],['green',38,56],['blue',38,56]]){
  position('camera_picker_icon_'+tool,iconX,tool==='motion'?16:23);
  position('camera_picker_label_'+tool,labelX,14);
 }
 ['motion','red','green','blue'].forEach((name,i)=>{const active=mode===1?i===0:mode===2&&i===color+1;visible('camera_tool_'+name+'_active',active);visible('camera_exit_'+name,active);});
 visible('camera_detection_exit',mode!==0);visible('camera_detection_chip',mode!==0);
 text('camera_active_label',mode===1?'移动':['红色','绿色','蓝色'][color]);
 text('camera_detection_status','1 处目标');
 let overlay=cameraDemo.querySelector('.vision-demo');
 if(!overlay){overlay=document.createElement('div');overlay.className='vision-demo';overlay.innerHTML=['red','green','blue'].map((name,i)=>'<div class="vision-target '+name+'"><i class="vision-box"></i></div>').join('');cameraDemo.append(overlay);}
 overlay.hidden=mode===0;overlay.style.transform=state.flip?'scaleX(-1)':'';
 overlay.querySelectorAll('.vision-target').forEach((node,i)=>{node.classList.toggle('moving',i===0);node.querySelector('.vision-box').hidden=mode===1?i!==0:i!==color;});
}
