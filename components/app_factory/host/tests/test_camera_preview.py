#!/usr/bin/env python3
"""Check the production UYVY preview's pixels, orientation and memory bounds."""
import os
from pathlib import Path
from _support import source_file, component_includes
import subprocess
import sys
import tempfile
from _support import controls_enabled

COMPONENT = Path(__file__).resolve().parents[2]
TEST = r'''
#include "factory_camera_preview.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

static uint16_t gray(unsigned y) {
 unsigned v=(298*(y-16)+128)>>8;
 return (uint16_t)(((v>>3)<<11)|((v>>2)<<5)|(v>>3));
}
/* Frozen row-major BT.601 path: independent of the production tile traversal. */
static bool reference(const uint8_t *data, unsigned width, unsigned height, unsigned stride,
                      uint16_t *pixels, unsigned ow, unsigned oh, bool flip) {
 unsigned cw=height*oh/ow,ch=height;
 if(cw>width){cw=width;ch=width*ow/oh;}cw&=~1U;
 if(!cw||!ch)return false;
 unsigned left=((width-cw)/2)&~1U,top=(height-ch)/2;
 for(unsigned y=0;y<oh;y++)for(unsigned x=0;x<ow;x++){
  unsigned sx=left+cw-1-y*cw/oh,sy=top+(flip?ow-1-x:x)*ch/ow;
  const uint8_t *p=data+(size_t)sy*stride+(sx&~1U)*2;
  int base=298*((int)p[(sx&1)?3:1]-16)+128,u=(int)p[0]-128,v=(int)p[2]-128;
  int r=(base+409*v)>>8,g=(base-100*u-208*v)>>8,b=(base+516*u)>>8;
  r=r<0?0:r>255?255:r;g=g<0?0:g>255?255:g;b=b<0?0:b>255?255:b;
  pixels[y*ow+x]=(uint16_t)(((r>>3)<<11)|((g>>2)<<5)|(b>>3));
 }
 return true;
}
static uint32_t seed=0x46414354;
static unsigned random_value(void){seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;return seed;}
int main(void) {
 uint8_t source[32];memset(source,0x80,sizeof(source));
 for(unsigned y=0;y<2;++y)for(unsigned x=0;x<4;++x)source[y*16+x*2+1]=(uint8_t)(32+16*(y*4+x));
 uint16_t guarded[10];for(unsigned i=0;i<10;++i)guarded[i]=0xDEAD;
 assert(factory_camera_preview_convert(source,sizeof(source),4,2,16,guarded+1,8,2,4,false));
 for(unsigned y=0;y<4;++y)for(unsigned x=0;x<2;++x)assert(guarded[1+y*2+x]==gray(32+16*(x*4+3-y)));
 assert(guarded[0]==0xDEAD&&guarded[9]==0xDEAD);
 uint16_t flipped[8];
 assert(factory_camera_preview_convert(source,sizeof(source),4,2,16,flipped,8,2,4,true));
 for(unsigned y=0;y<4;++y)for(unsigned x=0;x<2;++x)assert(flipped[y*2+x]==guarded[1+y*2+1-x]);
 assert(!factory_camera_preview_convert(source,31,4,2,16,flipped,8,2,4,false));
 assert(!factory_camera_preview_convert(source,32,4,2,6,flipped,8,2,4,false));
 assert(!factory_camera_preview_convert(source,32,3,2,16,flipped,8,2,4,false));
 assert(!factory_camera_preview_convert(source,32,4,2,16,flipped,7,2,4,false));
 assert(!factory_camera_preview_convert(source,32,4,2,16,flipped,8,0,4,false));
 assert(!factory_camera_preview_convert(source,32,4,2,16,flipped,8,481,4,false));
 assert(!factory_camera_preview_convert(source,32,UINT32_MAX,2,16,flipped,8,2,4,false));
 assert(!factory_camera_preview_convert(NULL,32,4,2,16,flipped,8,2,4,false));
 const unsigned widths[]={640,1024,1280},heights[]={480,768,720};
 for(unsigned i=0;i<3;++i){
  size_t stride=widths[i]*2+16,bytes=stride*heights[i];uint8_t *data=malloc(bytes);assert(data);
  memset(data,128,bytes);
  for(unsigned y=0;y<heights[i];++y)for(unsigned x=0;x<widths[i];++x)data[y*stride+x*2+1]=(uint8_t)(16+(x+y)%220);
  uint16_t *pixels=malloc((FACTORY_CAMERA_WIDTH*FACTORY_CAMERA_HEIGHT+2)*2);assert(pixels);pixels[0]=pixels[FACTORY_CAMERA_WIDTH*FACTORY_CAMERA_HEIGHT+1]=0xDEAD;
  assert(factory_camera_preview_convert(data,bytes,widths[i],heights[i],(uint32_t)stride,pixels+1,FACTORY_CAMERA_WIDTH*FACTORY_CAMERA_HEIGHT,FACTORY_CAMERA_WIDTH,FACTORY_CAMERA_HEIGHT,false));
  assert(pixels[0]==0xDEAD&&pixels[FACTORY_CAMERA_WIDTH*FACTORY_CAMERA_HEIGHT+1]==0xDEAD);
  assert(!factory_camera_preview_convert(data,bytes-1,widths[i],heights[i],(uint32_t)stride,pixels+1,FACTORY_CAMERA_WIDTH*FACTORY_CAMERA_HEIGHT,FACTORY_CAMERA_WIDTH,FACTORY_CAMERA_HEIGHT,false));
  free(pixels);free(data);
 }
 uint8_t black[]={128,16,128,16},white[]={128,235,128,235},red[]={90,81,240,81};uint16_t pixels[2];
 assert(factory_camera_preview_convert(black,4,2,1,0,pixels,2,1,2,false)&&pixels[0]==0&&pixels[1]==0);
 assert(factory_camera_preview_convert(white,4,2,1,0,pixels,2,1,2,false)&&pixels[0]==0xFFFF&&pixels[1]==0xFFFF);
 assert(factory_camera_preview_convert(red,4,2,1,0,pixels,2,1,2,false)&&(pixels[0]&0xF800)==0xF800&&(pixels[0]&0x7FF)<64);
 for(unsigned test=0;test<64;test++){
  unsigned w=test<2?640:2*(1+random_value()%1024),h=test<2?480:1+random_value()%768;
  unsigned ow=test<2?448:1+random_value()%480,oh=test<2?320:1+random_value()%480;
  unsigned stride=w*2+32;size_t bytes=(size_t)stride*h,n=(size_t)ow*oh;
  uint8_t *data=malloc(bytes);uint16_t *actual=malloc((n+2)*2),*expected=malloc(n*2);
  assert(data&&actual&&expected);
  for(size_t i=0;i<bytes;i++)data[i]=(uint8_t)random_value();
  for(unsigned flip=0;flip<2;flip++){
   memset(actual,0xAD,(n+2)*2);memset(expected,0xAD,n*2);
   bool want=reference(data,w,h,stride,expected,ow,oh,flip);
   assert(factory_camera_preview_convert(data,bytes,w,h,stride,actual+1,n,ow,oh,flip)==want);
   assert(!memcmp(actual+1,expected,n*2));assert(actual[0]==0xADAD&&actual[n+1]==0xADAD);
  }
  free(data);free(actual);free(expected);
 }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-preview-') as directory:
    root = Path(directory)
    (root/'test.c').write_text(TEST)
    exe = root/'test'
    llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
    compiler = os.environ.get('CC') or (str(llvm) if llvm.exists() else 'cc')
    sdk_flags = ['-isysroot', subprocess.check_output(['xcrun','--show-sdk-path'],text=True).strip()] if sys.platform == 'darwin' else []
    subprocess.run([compiler,*sdk_flags,'-std=c11','-O2','-Wall','-Wextra','-Werror',
                    '-fsanitize=address,undefined','-I'+str(COMPONENT), *component_includes(),str(source_file('factory_camera_preview.c')),
                    str(root/'test.c'),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
    if controls_enabled():
        production=(source_file('factory_camera_preview.c')).read_text()
        broken=production.replace('x < end_x;', 'x + 1U < end_x;')
        assert broken!=production
        (root/'broken.c').write_text(broken)
        subprocess.run([compiler,*sdk_flags,'-std=c11','-O2','-I'+str(COMPONENT), *component_includes(),str(root/'broken.c'),
                        str(root/'test.c'),'-o',str(exe)],check=True)
        assert subprocess.run([str(exe)],capture_output=True).returncode!=0, 'Missing tile columns escaped the pixel gate'
        print('PASS negative control rejects incomplete tiles')
print('Camera preview: PASS (128 random full-color/flip comparisons against frozen row traversal, BT.601, partial tiles, VGA/HD, truncation and canaries; ASan/UBSan)')
