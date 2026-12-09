#!/usr/bin/env python3
"""Export small native UI assets from the approved local first-use reference.

No device connection or remote service is used. The generated pictures are
opaque RGB PNGs; all controls and dynamic text remain native GSP objects.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "app/source"
ORIGINAL_QR = ROOT / "components/app_factory/ui/assets/first_use/support-qr-original.png"
OUTPUT = ROOT / "components/app_factory/ui/assets/first_use"
FONTS = ROOT / "components/app_factory/ui/fonts"
NODE = os.environ.get("FACTORY_NODE", shutil.which("node") or "node")
IMAGE_PYTHON = os.environ.get("FACTORY_IMAGE_PYTHON", sys.executable)
FONT_PYTHON = os.environ.get("FACTORY_FONT_PYTHON", sys.executable)
DEFAULT_BOLD = Path.home() / "Library/Fonts/NotoSansCJK.ttc"


CAPTURE_JS = r"""
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const [reference,output]=process.argv.slice(2);
const rect=r=>({x:r.x,y:r.y,w:r.width,h:r.height});
const crop=(r,pad=0)=>({x:Math.floor(r.x)-pad,y:Math.floor(r.y)-pad,
 w:Math.ceil(r.x+r.w)-Math.floor(r.x)+2*pad,
 h:Math.ceil(r.y+r.h)-Math.floor(r.y)+2*pad});

(async()=>{
 const browser=await chromium.launch({headless:true});
 const page=await browser.newPage({viewport:{width:480,height:480},deviceScaleFactor:4});
 await page.route('https://**/*',route=>route.abort());
 await page.goto('file://'+path.join(reference,'preview.html'));
 await page.evaluate(()=>document.fonts.ready);
 await page.addStyleTag({content:`
  html,body{margin:0!important;width:480px!important;height:480px!important;overflow:hidden!important}
  .design-shell{margin:0!important;padding:0!important;width:480px!important}
  .design-heading,.design-description,.design-tabs,.viz-row,[data-simulation-state]{display:none!important}
  #mosaico-home-directions{display:block!important;width:480px!important}
  #mosaico-home-directions .m-stage{display:block!important;width:480px!important}
  #mosaico-home-directions .m-scaler{width:480px!important;height:480px!important}
  #mosaico-home-directions .m-device{transform:none!important;border-radius:0!important}
  #mosaico-home-directions *,#mosaico-home-directions *:before,#mosaico-home-directions *:after{animation:none!important;transition:none!important}
  #mosaico-home-directions .m-rgb-led{opacity:.55!important;transform:none!important}
  #mosaico-home-directions .m-board-ir:after{opacity:.55!important}
 `});
 await page.evaluate(()=>document.querySelector('.m-device').classList.remove('is-intro'));
 const geometry=await page.locator('.m-device').evaluate(device=>{
  const d=device.getBoundingClientRect();
  const bounds=selector=>{const r=device.querySelector(selector).getBoundingClientRect();return{x:r.x-d.x,y:r.y-d.y,w:r.width,h:r.height};};
  const members=selector=>[...device.querySelectorAll(selector)].map(el=>{const r=el.getBoundingClientRect();return{x:r.x-d.x,y:r.y-d.y,w:r.width,h:r.height};});
  return {device:{w:d.width,h:d.height},cameraMark:bounds('.m-camera-mark'),
   lens:bounds('.m-camera-mark svg circle'),board:bounds('.m-board'),
   leds:members('.m-rgb-led'),touchPads:members('.m-touch-pad'),infrared:bounds('.m-board-ir'),pir:bounds('.m-board-pir'),light:bounds('.m-board-ldr'),
   supportIcons:members('.m-support-glyph'),supportChevrons:members('.m-entry-arrow'),
   titles:members('.m-card-title'),statuses:members('.m-status'),guides:members('.m-port'),
   portArrows:members('.m-port .m-lucide')};
 });
 const captures={};
 async function capture(name,bounds){
  const clip={x:bounds.x,y:bounds.y,width:bounds.w,height:bounds.h};
  await page.screenshot({path:path.join(output,name+'.capture.png'),clip});
  captures[name]={file:name+'.png',bounds};
 }
 await capture('module_board',{x:288,y:162,w:128,h:128});

 await page.addStyleTag({content:`
  #mosaico-home-directions .m-rgb-led{opacity:1!important;transform:scale(1.13)!important}
 `});
 const peakLEDs=await page.locator('.m-rgb-led').evaluateAll(elements=>elements.map(e=>{const r=e.getBoundingClientRect();return{x:r.x,y:r.y,w:r.width,h:r.height};}));
 for(let i=0;i<peakLEDs.length;i++)await capture('module_led_'+i,crop(peakLEDs[i],1));
 await page.addStyleTag({content:`
  #mosaico-home-directions .m-rgb-led{opacity:.55!important;transform:none!important}
  #mosaico-home-directions .m-touch-pad.left{box-shadow:inset 0 0 0 3px #FFF1D8!important}
 `});
 await capture('module_touch_pulse',crop(geometry.touchPads[0],1));
 await page.addStyleTag({content:`
  #mosaico-home-directions .m-touch-pad.left{box-shadow:none!important}
  #mosaico-home-directions .m-board-ir:after{opacity:1!important}
 `});
 await capture('module_ir_pulse',crop(geometry.infrared,1));
 await page.addStyleTag({content:`
  #mosaico-home-directions .m-camera-mark svg circle,
  #mosaico-home-directions .m-camera-mark .m-lens-focus,
  #mosaico-home-directions .m-camera-mark:after,
  #mosaico-home-directions .m-card-head,
  #mosaico-home-directions .m-card-title{visibility:hidden!important}
 `});
 await capture('camera_body',{x:32,y:148,w:192,h:156});

 await page.locator('.m-support-entry.community').click();
 await page.locator('.m-support-qr img').evaluate(i=>i.decode());
 const qr=rect(await page.locator('.m-support-qr').evaluate(e=>e.getBoundingClientRect().toJSON()));
 await capture('community_qr',qr);

 const iconSource=fs.readFileSync(path.join(reference,'icons.js'),'utf8');
 const icons=new Function(iconSource+';return mosaicoIcons;')();
 Object.assign(icons,{
  'refresh':'<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6.1 7a7 7 0 0 1 11.6-1L20 9M4 15l2.3 3A7 7 0 0 0 17.9 17"/>',
  'finger':'<path d="M9 11V5.5a1.5 1.5 0 0 1 3 0V11M12 9a1.5 1.5 0 0 1 3 0v3M15 10a1.5 1.5 0 0 1 3 0v3M18 12a1.5 1.5 0 0 1 3 0v4c0 3-2.5 6-5.5 6H12c-2 0-3-1-4-2.5l-4-5a1.6 1.6 0 0 1 2.4-2.1L9 15v-4"/><path d="M5 5a7 7 0 0 1 14 0" opacity=".35"/>'
  ,'motion':'<circle cx="12" cy="5" r="2"/><path d="M8 21v-6l-2-3 3-3h6l3 3-2 3v6M12 10v7M4 7a9 9 0 0 0 0 10M20 7a9 9 0 0 1 0 10"/>'
 });
 const iconStyles=[
  ['arrow_left_camera','arrow-left',20,'#F4F4F2','#151515',.76],
  ['arrow_right_module','arrow-right',20,'#FF6439','#20150F',.76],
  ['help','circle-help',24,'#1B1B1B','#EDEDED',1],
  ['community','messages-square',24,'#1B1B1B','#EDEDED',1],
  ['chevron','chevron-right',16,'#1B1B1B','#EDEDED',.58],
  ['folder','folder',24,'#242424','#E8E8E8',1],
  ['folder_dark','folder',24,'#F4F4F2','#151515',1],
  ['file','file-text',24,'#242424','#E8E8E8',1],
  ['keys','toggle-right',24,'#242424','#E8E8E8',1],
  ['cpu','cpu',24,'#242424','#E8E8E8',1],
  ['sun','sun',24,'#242424','#E8E8E8',1],
  ['flip','flip-horizontal-2',24,'#242424','#E8E8E8',1],
  ['infrared','waves',24,'#FF6439','#20150F',1],
  ['back','arrow-left',24,'#242424','#E8E8E8',1],
  ['arrow_next','arrow-right',20,'#F4F4F2','#151515',1],
  ['question_detail','circle-help',25,'#0B0B0B','#B4B4B4',1],
  ['expand','chevron-down',19,'#242424','#A4A4A4',1],
  ['collapse','chevron-down',19,'#242424','#A4A4A4',1,180],
  ['camera_small','camera',24,'#242424','#E8E8E8',1],
  ['module_small','cpu',24,'#242424','#E8E8E8',1],
  ['camera_wait','camera',24,'#0B0B0B','#E8E8E8',1],
  ['module_wait','cpu',24,'#0B0B0B','#E8E8E8',1],
  ['chevron_surface','chevron-right',16,'#242424','#B4B4B4',1],
  ['folder_orange','folder',24,'#FF6439','#151515',1],
  ['arrow_orange','arrow-right',20,'#FF6439','#151515',1],
  ['refresh_paper','refresh',20,'#F4F4F2','#151515',1],
  ['motion_gray','motion',24,'#242424','#B4B4B4',1],
  ['motion_active','motion',24,'#242424','#FF6439',1],
  ['sun_small','sun',16,'#242424','#B4B4B4',1],
 ];
 for(const [name,icon,size,bg,fg,opacity,rotation=0] of iconStyles){
  await page.setContent('<style>html,body{margin:0;padding:0;background:'+bg+'}svg{display:block;width:'+size+'px;height:'+size+'px;color:'+fg+';opacity:'+opacity+';transform:rotate('+rotation+'deg)}</style><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+icons[icon]+'</svg>');
  await capture(name,{x:0,y:0,w:size,h:size});
  captures[name].background=bg;
 }
 for(const active of [false,true]){
  const name=active?'touch_pad_active':'touch_pad_idle';
  const dots=Array.from({length:55},(_,i)=>'<circle cx="'+(11+(i%11)*16)+'" cy="'+(10+Math.floor(i/11)*16)+'" r=".7"/>').join('');
  const color=active?'#FF6439':'#292929';
  await page.setContent('<style>html,body{margin:0;background:#F4F4F2}svg{display:block}</style><svg width="182" height="84" viewBox="0 0 182 84" xmlns="http://www.w3.org/2000/svg"><g fill="#B4B4B4" opacity=".24">'+dots+'</g>'+(active?'<circle cx="91" cy="42" r="29" fill="none" stroke="#FF6439" opacity=".22"/>':'')+'<g transform="translate(67 18) scale(2)" fill="none" stroke="'+color+'" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round">'+icons.finger+'</g></svg>');
  await capture(name,{x:0,y:0,w:182,h:84});captures[name].background='#F4F4F2';
 }
 for(const [name,w,h,bg] of [['focus_canvas',66,66,'#F4F4F2'],['preview_canvas',448,320,'#E8E8E8']]){
  await page.setContent('<style>html,body{margin:0;padding:0;background:'+bg+'}</style>');
  await capture(name,{x:0,y:0,w,h});captures[name].background=bg;
 }
 fs.writeFileSync(path.join(output,'capture.json'),JSON.stringify({browser:browser.version(),geometry,captures},null,2)+'\n');
 await browser.close();
})().catch(error=>{console.error(error.stack);process.exit(1)});
"""


CONVERT_PY = r"""
from pathlib import Path
from PIL import Image
import hashlib,json,sys,zxingcpp
root=Path(sys.argv[1])
meta=json.loads((root/'capture.json').read_text())
for name,item in meta['captures'].items():
    bounds=item['bounds']
    size=(round(bounds['w']),round(bounds['h']))
    with Image.open(root/(name+'.capture.png')) as image:
        image=image.convert('RGB').resize(size,Image.Resampling.LANCZOS)
        image.save(root/item['file'],optimize=True)
        item['mode']='RGB'
for corner,cx,cy,x,y in [('tl',24,24,16,76),('tr',0,24,440,76),('bl',24,0,16,372),('br',0,0,440,372)]:
    image=Image.new('RGBA',(24,24),(11,11,11,0))
    for py in range(24):
        for px in range(24):
            outside=0
            for sy in range(4):
                for sx in range(4):
                    dx=px+(sx+.5)/4-cx
                    dy=py+(sy+.5)/4-cy
                    outside += dx*dx+dy*dy > 24*24
            image.putpixel((px,py),(11,11,11,round(255*outside/16)))
    name='camera_corner_'+corner
    image.save(root/(name+'.png'),optimize=True)
    meta['captures'][name]={'file':name+'.png','bounds':{'x':x,'y':y,'w':24,'h':24},'mode':'RGBA','samples_per_axis':4,'alpha_policy':'black outside rounded preview, transparent inside'}
(root/'capture.json').write_text(json.dumps(meta,indent=2)+'\n')
original=zxingcpp.read_barcodes(Image.open(sys.argv[2]))
rendered=zxingcpp.read_barcodes(Image.open(root/'community_qr.png'))
if not original or not rendered or original[0].text != rendered[0].text:
    raise SystemExit('Rendered community QR does not match the original')
english=zxingcpp.read_barcodes(Image.open(sys.argv[3]))
if not english or english[0].text == original[0].text:
    raise SystemExit('English community QR must decode to its own destination')
verification={'same_payload':True,'payload_sha256':hashlib.sha256(original[0].text.encode()).hexdigest(),
              'english_original_decodes':True,'english_payload_sha256':hashlib.sha256(english[0].text.encode()).hexdigest()}
(root/'qr-check.json').write_text(json.dumps(verification,indent=2)+'\n')
"""


FONT_PY = r"""
from fontTools.ttLib import TTFont
from fontTools import subset
from pathlib import Path
import hashlib,json,sys
source,face,target,chars,style=sys.argv[1:]
font=TTFont(source,fontNumber=int(face),recalcTimestamp=False)
text=Path(chars).read_text()
required=set(range(32,127))|{0xFF05}
unicodes=required|set(map(ord,text))
missing=sorted(c for c in unicodes if (c in required or c>=0x2E80) and c not in font.getBestCmap())
if missing:
    raise SystemExit(style+' source misses: '+''.join(map(chr,missing)))
options=subset.Options()
options.hinting=False
options.recalc_timestamp=False
options.layout_features=['*']
subsetter=subset.Subsetter(options=options)
subsetter.populate(unicodes=unicodes)
subsetter.subset(font)
for record in font['name'].names:
    value={1:'Mosaico Factory UI',2:style,4:'Mosaico Factory UI '+style,6:'MosaicoFactoryUI-'+style,16:'Mosaico Factory UI',17:style}.get(record.nameID)
    if value is not None:
        record.string=value.encode(record.getEncoding())
font.save(target)
codepoints=font.getBestCmap()
assert required <= set(codepoints)
metadata={'file':Path(target).name,'family':'Mosaico Factory UI','style':style,'source':Path(source).name,'face_index':int(face),'glyph_count':len(codepoints),'ascii_32_126':True,'fullwidth_percent':True,'characters':''.join(map(chr,sorted(codepoints))),'codepoints_sha256':hashlib.sha256(','.join(format(c,'X') for c in sorted(codepoints)).encode()).hexdigest()}
Path(target).with_suffix('.json').write_text(json.dumps(metadata,indent=2)+'\n')
print(style+' subset:',len(codepoints),'glyphs')
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text_corpus():
    paths = [*ROOT.glob("components/app_factory/**/*.c"),
             *ROOT.glob("components/app_factory/**/*.h"),
             ROOT / "components/app_factory/ui/main.json",
             ROOT / "components/app_factory/ui/locales/strings.json",
             ROOT / "mosaico-ideas.json"]
    supplied = (
        "相机预览多功能体验插入后自动识别待接入已识别识别中插在左侧右侧"
        "遇到问题加入社群文件设备排查扫码交流模块无法识别？按键无响应？"
        "查看存储空间？摄像头模块交互模块读取信息烧写并校验确认烧写取消"
        "烧写完成校验通过失败无法读取请插入对应接口不可写入正在修复"
        "总容量已使用可用空间存储未就绪刷新返回按键测试AI按键BOOT未按下"
        "已按下左触摸右触摸未触摸PIR感应未触发光敏电阻红外发送文件列表"
        "存储信息加入Mosaico社群扫码加入目录预览上级没有文件删除确认删除"
        "按键IO高电平低电平相机翻转补光检查画面开始体验读取模块信息％"
    )
    return supplied + "\n" + "\n".join(path.read_text() for path in paths)


def make_font(temp, source, face, style):
    chars = temp / "font-characters.txt"
    chars.write_text(text_corpus())
    target = temp / ("FactoryUI-" + style + ".otf")
    subprocess.run([FONT_PYTHON, "-", str(source), str(face), str(target), str(chars), style],
                   input=FONT_PY, text=True, check=True)
    return target


def make_assets(temp):
    subprocess.run([NODE, "-", str(REFERENCE), str(temp)], input=CAPTURE_JS,
                   text=True, check=True, cwd=ROOT)
    subprocess.run([IMAGE_PYTHON, "-", str(temp),
                    str(ORIGINAL_QR),
                    str(ROOT / "components/app_factory/ui/assets/community-qr-en-original.png")], input=CONVERT_PY,
                   text=True, check=True)
    return json.loads((temp / "capture.json").read_text())


def write_or_check(source, target, check, mismatches):
    if check:
        if not target.exists() or source.read_bytes() != target.read_bytes():
            mismatches.append(str(target.relative_to(ROOT)))
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def make_inactive_assets(temp, check, mismatches):
    """Recompose home backgrounds while preserving the approved foregrounds."""
    script = r'''
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw
from collections import deque
import json,sys
source, target = map(Path, sys.argv[1:])
scene = json.loads((source.parents[1] / 'main.json').read_text())
def background(token):
    color = scene['themes'][token]['default']
    rgb = [int(color[i:i+2], 16) for i in (1, 3, 5)]
    # Match the runtime RGB888-to-RGB565 fill before the image is encoded.
    return tuple(((v >> (8-b)) << (8-b)) | ((v >> (8-b)) >> (2*b-8))
                 for v,b in zip(rgb,(5,6,5)))
camera_bg, module_bg = background('home_camera_bg'), background('home_interact_bg')
def save(name, image):
    image.convert('RGB').save(target / (name + '.png'), optimize=True)
def composite(image, bg):
    return Image.alpha_composite(Image.new('RGBA', image.size, bg+(255,)), image.convert('RGBA'))

camera = Image.open(source / 'camera_body.png').convert('RGB')
gray = ImageOps.grayscale(camera)
width,height = camera.size
outside = bytearray(width*height)
queue = deque([(x,y) for x in range(width) for y in (0,height-1)] +
              [(x,y) for y in range(height) for x in (0,width-1)])
while queue:
    x,y = queue.popleft()
    if not (0 <= x < width and 0 <= y < height) or outside[y*width+x] or gray.getpixel((x,y)) <= 40:
        continue
    outside[y*width+x] = 1
    queue.extend(((x-1,y),(x+1,y),(x,y-1),(x,y+1)))
sprite = camera.convert('RGBA')
for y in range(height):
    for x in range(width):
        if outside[y*width+x]:
            alpha = round(255*max(0,min(1,(244-gray.getpixel((x,y)))/223)))
            sprite.putpixel((x,y),(21,21,21,alpha))
gray = ImageOps.grayscale(sprite.convert('RGB'))
channels = [gray.point([round(a+(b-a)*max(0,min(1,(v-21)/223))) for v in range(256)])
            for a,b in zip((125,125,120),(244,244,242))]
muted = Image.merge('RGB',channels).convert('RGBA')
muted.putalpha(sprite.getchannel('A'))
save('camera_body_inactive',composite(muted,camera_bg))

board = Image.open(source / 'module_board.png').convert('RGB')
mask = Image.new('L',(512,512))
ImageDraw.Draw(mask).rounded_rectangle((0,0,511,511),radius=32,fill=255)
mask = mask.resize(board.size,Image.Resampling.LANCZOS)
anchor = Image.new('RGB',(1,1),(255,100,57)).convert('L').getpixel((0,0))
table = [round(v*198/anchor) if v <= anchor else round(198+(v-anchor)*57/(255-anchor)) for v in range(256)]
muted = ImageOps.grayscale(board).point(table).convert('RGB')
save('module_board_inactive',Image.composite(muted,Image.new('RGB',board.size,module_bg),mask))

'''
    subprocess.run([IMAGE_PYTHON, "-", str(OUTPUT), str(temp)], input=script, text=True, check=True)
    for name in ("camera_body_inactive.png", "module_board_inactive.png"):
        write_or_check(temp / name, OUTPUT / name, check, mismatches)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--font-only", action="store_true")
    parser.add_argument("--module-states-only", action="store_true", help="Derive home card/state rasters without recapturing assets or fonts")
    parser.add_argument("--bold-source", type=Path, default=DEFAULT_BOLD)
    parser.add_argument("--face-index", type=int, default=37)
    parser.add_argument("--regular-source", type=Path)
    parser.add_argument("--regular-face-index", type=int, default=27)
    args = parser.parse_args()
    mismatches = []
    with tempfile.TemporaryDirectory(prefix="factory-assets-") as directory:
        temp = Path(directory)
        if args.module_states_only:
            make_inactive_assets(temp, args.check, mismatches)
            if mismatches:
                raise SystemExit("Stale inactive assets: " + ", ".join(mismatches))
            print("Home inactive assets are current" if args.check else "Generated home inactive assets")
            return 0
        font_metadata = []
        for style, source, face in [
                ("Bold", args.bold_source, args.face_index),
                ("Regular", args.regular_source or args.bold_source,
                 args.regular_face_index)]:
            font = make_font(temp, source, face, style)
            write_or_check(font, FONTS / font.name, args.check, mismatches)
            metadata = json.loads(font.with_suffix('.json').read_text())
            metadata['sha256'] = sha(font)
            font_metadata.append(metadata)
        module_font = temp / "MosaicoModules.ttf"
        subprocess.run([FONT_PYTHON, str(ROOT / "tools/generate_module_icons.py"),
                        "--output", str(module_font)], check=True)
        write_or_check(module_font, FONTS / module_font.name, args.check, mismatches)
        font_manifest = temp / "FactoryUI-manifest.json"
        font_manifest.write_text(json.dumps({"fonts": font_metadata, "module_symbols": {"file": module_font.name, "sha256": sha(module_font), "symbols": 11, "module_symbols": 9, "layers": 2}}, indent=2) + "\n")
        write_or_check(font_manifest, FONTS / font_manifest.name,
                       args.check, mismatches)
        if not args.font_only:
            captured = make_assets(temp)
            for item in captured["captures"].values():
                write_or_check(temp / item["file"], OUTPUT / item["file"],
                               args.check, mismatches)
            original = ORIGINAL_QR
            manifest = {
                "reference": str(REFERENCE.relative_to(ROOT) / "preview.html"),
                "reference_sha256": sha(REFERENCE / "preview.html"),
                "render": {"device": [480, 480], "supersample": 4,
                           "output": "RGB PNG plus compile-time RGBA corner masks", "browser": captured["browser"]},
                "fonts_manifest": "../../fonts/FactoryUI-manifest.json",
                "geometry": captured["geometry"],
                "lens": {"center": [128, 232.48], "canvas": [95, 199, 66, 66],
                         "black_radius": 19.44, "black_stroke": 4.536,
                         "focus_radius": 25.92, "focus_stroke": 1.08,
                         "red_radius": 3.24, "period_ms": 5800,
                         "key_times": [0, .24, .41, .53, .77, 1],
                         "focus_angles": [-22, -22, 34, 34, -22, -22],
                         "focus_scales": [1, 1, .94, .94, 1, 1],
                         "glass_scales": [1, 1, .91, .91, 1, 1],
                         "easing": [.45, 0, .25, 1]},
                "assets": captured["captures"],
                "sources": {"original_qr_sha256": sha(original),
                            "english_qr_sha256": sha(ROOT / "components/app_factory/ui/assets/community-qr-en-original.png"),
                            "icons": str(REFERENCE.relative_to(ROOT) / "icons.js")},
                "qr_verification": json.loads((temp / "qr-check.json").read_text()),
            }
            for item in manifest["assets"].values():
                item["sha256"] = sha(temp / item["file"])
            manifest_path = temp / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
            write_or_check(manifest_path, OUTPUT / manifest_path.name,
                           args.check, mismatches)
            make_inactive_assets(temp, args.check, mismatches)
    if mismatches:
        print("Stale factory assets:\n" + "\n".join(mismatches), file=sys.stderr)
        return 1
    print("Factory UI assets are current" if args.check else "Generated factory UI assets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
