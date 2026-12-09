#!/usr/bin/env python3
"""Exercise real detection, rejection, tracking and clipped overlays under ASan/UBSan."""
import os
from pathlib import Path
from _support import source_file, component_includes
import subprocess
import tempfile

component = Path(__file__).resolve().parents[2]
TEST = r'''
#include "factory_vision.h"
#include "factory_camera_preview.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define W FACTORY_CAMERA_WIDTH
#define H FACTORY_CAMERA_HEIGHT
static uint16_t frame[W*H+2];
static factory_vision_t *vision;
static uint32_t now;
static uint16_t rgb(unsigned r,unsigned g,unsigned b){return (uint16_t)(((r>>3)<<11)|((g>>2)<<5)|(b>>3));}
static void clear(unsigned value){for(unsigned i=0;i<W*H;++i)frame[i+1]=rgb(value,value,value);}
static void rect(unsigned x,unsigned y,unsigned w,unsigned h,uint16_t color){
 for(unsigned yy=y;yy<y+h&&yy<H;++yy)for(unsigned xx=x;xx<x+w&&xx<W;++xx)frame[1+yy*W+xx]=color;
}
static factory_vision_result_t run(factory_vision_mode_t mode,factory_vision_color_t color){
 factory_vision_result_t result;now+=100;
 assert(factory_vision_process(vision,frame+1,W*H,W,H,mode,color,now,&result));
 for(unsigned i=0;i<result.count;++i)assert(result.boxes[i].x+result.boxes[i].w<=W&&result.boxes[i].y+result.boxes[i].h<=H);
 return result;
}
static double overlap(factory_vision_box_t a,unsigned x,unsigned y,unsigned w,unsigned h){
 unsigned l=a.x>x?a.x:x,t=a.y>y?a.y:y,r=a.x+a.w<x+w?a.x+a.w:x+w,b=a.y+a.h<y+h?a.y+a.h:y+h;
 unsigned intersection=l<r&&t<b?(r-l)*(b-t):0;
 return (double)intersection/(a.w*a.h+w*h-intersection);
}
int main(void){
 size_t bytes=factory_vision_workspace_size();assert(bytes<=256*1024);
 void *workspace=malloc(bytes);assert(workspace);
 vision=factory_vision_init(workspace,bytes);assert(vision);
 assert(!factory_vision_init((char*)workspace+1,bytes-1));
 assert(!factory_vision_init(NULL,bytes));
 frame[0]=0x1234;frame[W*H+1]=0x5678;
 /* Three targets coexist; only the selected hue may become a result. */
 const unsigned xs[]={30,170,305},ys[]={50,145,60},ws[]={80,75,70},hs[]={58,55,60};
 const uint16_t colors[]={0xf800,0x07e0,0x001f};
 for(unsigned selected=0;selected<3;++selected){
  factory_vision_reset(vision);clear(72);
  for(unsigned i=0;i<3;++i)rect(xs[i],ys[i],ws[i],hs[i],colors[i]);
  assert(!run(FACTORY_VISION_COLOR,(factory_vision_color_t)selected).count);
  factory_vision_result_t r=run(FACTORY_VISION_COLOR,(factory_vision_color_t)selected);
  assert(r.count==1&&overlap(r.boxes[0],xs[selected],ys[selected],ws[selected],hs[selected])>.75);
 }
 /* Hue wrap, moderate saturation and a dim red target remain detectable. */
 const uint16_t reds[]={0xf802,0xe0a9,0x79e7,0x50a1};
 for(unsigned i=0;i<4;++i){
  factory_vision_reset(vision);clear(55);rect(100,80,90,70,reds[i]);
  run(FACTORY_VISION_COLOR,FACTORY_VISION_RED);
  assert(run(FACTORY_VISION_COLOR,FACTORY_VISION_RED).count==1);
 }
 /* Gray and deterministic colored impulse noise must not form tracked boxes. */
 factory_vision_reset(vision);
 for(unsigned n=0;n<5;++n){clear(95);for(unsigned i=n;i<W*H;i+=193)frame[1+i]=colors[n%3];
  assert(!run(FACTORY_VISION_COLOR,FACTORY_VISION_RED).count);}
 clear(60);rect(80,50,80,60,0xf800);assert(!run(FACTORY_VISION_COLOR,FACTORY_VISION_RED).count);
 for(unsigned n=0;n<3;++n){clear(60);assert(!run(FACTORY_VISION_COLOR,FACTORY_VISION_RED).count);}
 /* A neutral surface with warm/cool cast must not become a primary-color target. */
 const uint16_t neutral[]={rgb(125,88,84),rgb(80,115,84),rgb(80,85,115)};
 for(unsigned selected=0;selected<3;++selected){
  factory_vision_reset(vision);
  for(unsigned n=0;n<4;++n){rect(0,0,W,H,neutral[selected]);assert(!run(FACTORY_VISION_COLOR,(factory_vision_color_t)selected).count);}
  rect(100,80,90,70,colors[selected]);run(FACTORY_VISION_COLOR,(factory_vision_color_t)selected);
  factory_vision_result_t r=run(FACTORY_VISION_COLOR,(factory_vision_color_t)selected);
  assert(r.count==1&&overlap(r.boxes[0],100,80,90,70)>.75);
 }
 /* Full masks exercise the maximum queue, and off-screen overlays stay bounded. */
 factory_vision_reset(vision);clear(0);rect(0,0,W,H,0x001f);
 run(FACTORY_VISION_COLOR,FACTORY_VISION_BLUE);
 factory_vision_result_t full=run(FACTORY_VISION_COLOR,FACTORY_VISION_BLUE);assert(full.count==1);
 factory_vision_draw(frame+1,W*H,W,H,&full,FACTORY_VISION_COLOR,FACTORY_VISION_BLUE);
 full.count=255;full.boxes[0]=(factory_vision_box_t){65530,65530,65530,65530};
 factory_vision_draw(frame+1,W*H,W,H,&full,FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 assert(frame[0]==0x1234&&frame[W*H+1]==0x5678);
 /* Mirror/crop alignment is automatic because detection sees displayed pixels. */
 factory_vision_reset(vision);clear(65);rect(W-110,30,70,55,0x07e0);
 run(FACTORY_VISION_COLOR,FACTORY_VISION_GREEN);
 factory_vision_result_t flipped=run(FACTORY_VISION_COLOR,FACTORY_VISION_GREEN);
 assert(flipped.count==1&&overlap(flipped.boxes[0],W-110,30,70,55)>.75);
 /* Static scenes, gradual exposure and small grayscale noise stay quiet. */
 factory_vision_reset(vision);
 for(unsigned n=0;n<7;++n){clear(50+n*8);for(unsigned i=0;i<W*H;i+=97)frame[1+i]=rgb(51+n*8,51+n*8,51+n*8);
  assert(!run(FACTORY_VISION_MOTION,FACTORY_VISION_RED).count);}
 clear(220);assert(!run(FACTORY_VISION_MOTION,FACTORY_VISION_RED).count);
 /* Equal-luminance colors are motion even when their grayscale values match. */
 factory_vision_reset(vision);clear(80);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 factory_vision_result_t difficult={0};
 for(unsigned n=0;n<4;++n){clear(80);rect(45+6*n,75,95,70,rgb(220,20,20));difficult=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);}
 assert(difficult.count>0);
 /* Slow, low-contrast motion must accumulate against a stable background. */
 factory_vision_reset(vision);clear(80);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 for(unsigned n=0;n<9;++n){clear(80);rect(100+n,80,100,80,rgb(99,89,76));difficult=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);}
 assert(difficult.count>0);
 /* A close hand can cover most of the picture without becoming a scene reset. */
 factory_vision_reset(vision);clear(55);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 for(unsigned n=0;n<3;++n){clear(55);rect(W/16+n*2,H/16,W*7/8,H*7/8,rgb(190,170,145));difficult=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);}
 assert(difficult.count>0&&difficult.status==FACTORY_VISION_READY);
 /* Fast targets do not disappear merely because tracks cannot match twice. */
 factory_vision_reset(vision);clear(55);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 for(unsigned n=0;n<4;++n){clear(55);rect(20+80*n,80,60,70,0xffff);difficult=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);assert(difficult.count>0);}
 /* Dense independent RGB sensor noise is not a moving foreground region. */
 factory_vision_reset(vision);unsigned rng=17;
 for(unsigned n=0;n<9;++n){
  for(unsigned i=0;i<W*H;++i){rng=rng*1664525U+1013904223U;unsigned r=78+(rng>>28);rng=rng*1664525U+1013904223U;unsigned g=78+(rng>>28);rng=rng*1664525U+1013904223U;unsigned b=78+(rng>>28);frame[1+i]=rgb(r,g,b);}
  difficult=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);assert(!difficult.count);
 }
 /* Spatially correlated chroma grain stays quiet without hiding a moving hand. */
 factory_vision_reset(vision);
 for(unsigned n=0;n<36;++n){
  for(unsigned y=0;y<H;y+=4)for(unsigned x=0;x<W;x+=4){
   rng=rng*1664525U+1013904223U;unsigned r=65+((rng>>24)&63);
   rng=rng*1664525U+1013904223U;unsigned g=65+((rng>>24)&63);
   rng=rng*1664525U+1013904223U;unsigned b=65+((rng>>24)&63);
   rect(x,y,4,4,rgb(r,g,b));
  }
  if(n>=24)rect(50+(n-24)*7,75,90,70,rgb(195,165,135));
  difficult=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
  if(n>=8&&n<24)assert(!difficult.count);
 }
 assert(difficult.count>0);
 /* A translating object is localized, then disappears after it stops moving. */
 factory_vision_reset(vision);clear(55);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 factory_vision_result_t motion={0};
 for(unsigned n=0;n<5;++n){clear(55);rect(65+8*n,65,100,70,rgb(200,180,140));motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);}
 assert(motion.count>=1);double best=0;
 for(unsigned i=0;i<motion.count;++i){double iou=overlap(motion.boxes[i],97,65,100,70);if(iou>best)best=iou;}
 assert(best>.55);
 for(unsigned n=0;n<20;++n)motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 assert(!motion.count);
 /* Two separated moving regions remain independently boxed. */
 factory_vision_reset(vision);clear(55);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 for(unsigned n=0;n<4;++n){clear(55);rect(35+7*n,25,65,40,0xffff);rect(270-6*n,170,65,40,0xffff);motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);}
 assert(motion.count==2);
 /* A moving hand changes automatic exposure/white balance, not the whole scene. */
 factory_vision_reset(vision);
 for(unsigned n=0;n<8;++n){
  for(unsigned y=0;y<H;++y)for(unsigned x=0;x<W;++x){
   unsigned c=35+(x/55)*10+(y/65)*6;
   frame[1+y*W+x]=rgb((c*(256+14*n))/256+n,(c*(256+10*n))/256+n,(c*(256+8*n))/256+n);
  }
  if(n)rect(80+n*6,85,75,65,rgb(200,150,110));
  motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
  if(n>=2){assert(motion.count>0);for(unsigned i=0;i<motion.count;++i)assert(overlap(motion.boxes[i],80+n*6,85,75,65)>.10);}
 }
 /* Distributed camera jitter must not produce a full-frame moving object. */
 factory_vision_reset(vision);
 for(unsigned n=0;n<7;++n){
  for(unsigned y=0;y<H;++y)for(unsigned x=0;x<W;++x){unsigned c=((x+n*3)/16+y/14)%2?110:50;frame[1+y*W+x]=rgb(c,c,c);}
  assert(!run(FACTORY_VISION_MOTION,FACTORY_VISION_RED).count);
 }
 /* Small hand shake on a plain wall must not need distributed scene texture. */
 factory_vision_reset(vision);
 for(unsigned n=0;n<12;++n){
  const int offset=(int)(n%3)*3-3;
  for(unsigned y=0;y<H;++y)for(unsigned x=0;x<W;++x){unsigned c=(int)x+offset<200?60:140;frame[1+y*W+x]=rgb(c,c,c);}
  assert(!run(FACTORY_VISION_MOTION,FACTORY_VISION_RED).count);
 }
 /* An object present at startup still moves beyond the bounded jitter margin. */
 factory_vision_reset(vision);clear(55);rect(80,65,90,70,0xffff);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 for(unsigned n=1;n<=16;++n){clear(55);rect(80+n,65,90,70,0xffff);motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);}
 assert(motion.count>0);
 /* IMU evidence permits low-texture handheld drift, independent targets remain. */
 factory_vision_set_camera_motion(vision,1);factory_vision_reset(vision);
 for(unsigned n=0;n<12;++n){
  for(unsigned y=0;y<H;++y)for(unsigned x=0;x<W;++x){unsigned c=x+n*3<210?60:140;frame[1+y*W+x]=rgb(c,c,c);}
  assert(!run(FACTORY_VISION_MOTION,FACTORY_VISION_RED).count);
 }
 factory_vision_reset(vision);clear(55);run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 for(unsigned n=0;n<5;++n){clear(55);rect(50+n*8,70,85,65,0xffff);motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);}
 assert(motion.count>0);
 factory_vision_set_camera_motion(vision,2);
 motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 assert(!motion.count&&motion.status==FACTORY_VISION_SCENE_CHANGED);
 factory_vision_set_camera_motion(vision,0);
 assert(!run(FACTORY_VISION_MOTION,FACTORY_VISION_RED).count);
 /* A moving foreground target remains detectable during small camera shifts. */
 factory_vision_reset(vision);
 for(unsigned n=0;n<7;++n){
  for(unsigned y=0;y<H;++y)for(unsigned x=0;x<W;++x){unsigned c=((x+n*3)/16+y/14)%2?110:50;frame[1+y*W+x]=rgb(c,c,c);}
  if(n)rect(60+12*n,80,90,60,0xffff);
  motion=run(FACTORY_VISION_MOTION,FACTORY_VISION_RED);
 }
 assert(motion.count>=1);
 /* Selection, mode and long-gap changes clear stale results; throttle and wrap work. */
 factory_vision_reset(vision);clear(55);rect(100,60,90,60,0xf800);
 run(FACTORY_VISION_COLOR,FACTORY_VISION_RED);assert(run(FACTORY_VISION_COLOR,FACTORY_VISION_RED).count==1);
 assert(!run(FACTORY_VISION_COLOR,FACTORY_VISION_GREEN).count);
 factory_vision_result_t result;
 assert(!factory_vision_process(vision,frame+1,W*H,W,H,FACTORY_VISION_PREVIEW,FACTORY_VISION_RED,now,&result)&&!result.count);
 now=UINT32_MAX-150;run(FACTORY_VISION_COLOR,FACTORY_VISION_RED);
 assert(!factory_vision_process(vision,frame+1,W*H,W,H,FACTORY_VISION_COLOR,FACTORY_VISION_RED,now+30,&result));
 assert(run(FACTORY_VISION_COLOR,FACTORY_VISION_RED).count==1);
 now+=1000;assert(!run(FACTORY_VISION_COLOR,FACTORY_VISION_RED).count);
 assert(!factory_vision_process(vision,NULL,0,W,H,FACTORY_VISION_COLOR,FACTORY_VISION_RED,now,&result));
 assert(result.status==FACTORY_VISION_UNAVAILABLE);
 assert(!factory_vision_process(vision,frame+1,2,W,H,FACTORY_VISION_COLOR,FACTORY_VISION_RED,now,&result));
 free(workspace);
 printf("Vision: PASS workspace=%zu bytes; selected colors, shade/noise, motion/still/exposure/jitter, multi-region, tracking, mirror, clipping and lifecycle\n",bytes);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-vision-') as temporary:
    root = Path(temporary)
    source, binary = root/'test.c', root/'test'
    source.write_text(TEST)
    llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
    compiler = os.environ.get('CC') or (str(llvm) if llvm.exists() else 'cc')
    sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip() if __import__('sys').platform == 'darwin' else ''
    sdk_flags = ['-isysroot', sdk] if sdk else []
    subprocess.run([compiler, *sdk_flags, '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-I'+str(component), *component_includes(),
                    os.environ.get('FACTORY_VISION_SOURCE',str(source_file('factory_vision.c'))), str(source_file('factory_motion_bg.c')), str(source), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
