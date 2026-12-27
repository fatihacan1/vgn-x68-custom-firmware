"""Build one native pixel desktop, replacing the original screen dispatcher.

Uses the owner's exact V0113 payload; never accesses USB. LLVM and Pillow are
build-time dependencies. The source C renderer is also run as a host DLL to
produce previews from the identical drawing code.
"""
from pathlib import Path
import argparse, ctypes, hashlib, json, subprocess, sys, zlib
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1]
LLVM=Path('C:/Program Files/LLVM/bin')
def tool(name):
 """LLVM if installed, otherwise the same tools from the pip package ziglang."""
 if (LLVM/(name+'.exe')).exists():return [str(LLVM/(name+'.exe'))]
 zig=[sys.executable,'-m','ziglang']
 return {'clang':zig+['clang'],'ld.lld':zig+['ld.lld'],'lld-link':zig+['lld-link']}[name]
def elf(path):
 """Flat image and global symbols of the linked RV32 ELF (no objcopy/nm needed)."""
 data=path.read_bytes();u=lambda at,n:int.from_bytes(data[at:at+n],'little')
 table=u(32,4);sections=[[u(table+40*i+4*j,4) for j in range(10)] for i in range(u(48,2))]
 loaded=[s for s in sections if s[2]&2 and s[1]==1 and s[5]]
 base=min(s[3] for s in loaded);image=bytearray(max(s[3]+s[5] for s in loaded)-base)
 for s in loaded:image[s[3]-base:s[3]-base+s[5]]=data[s[4]:s[4]+s[5]]
 names={}
 for s in sections:
  if s[1]!=2:continue
  strings=sections[s[6]][4]
  for at in range(s[4],s[4]+s[5],16):
   start=strings+u(at,4);names[data[start:data.index(0,start)].decode()]=u(at+4,4)
 return base,bytes(image),names
sys.path.insert(0,str(ROOT))
from x68.firmware import SCREEN_KEY_PATCHES, validate_v0113
from PIL import Image

def rgb565(im):
 return b''.join((((r>>3)<<11)|((g>>2)<<5)|(b>>3)).to_bytes(2,'big') for r,g,b in im.getdata())
def decode(data):
 values=[int.from_bytes(data[i:i+2],'big') for i in range(0,len(data),2)]
 im=Image.new('RGB',(160,96));im.putdata([(((v>>11)&31)*255//31,((v>>5)&63)*255//63,(v&31)*255//31) for v in values]);return im
def redirect():
 # RAM 0x7110 -> flash 0x20027664, through t1, preserving the caller's ra.
 delta=0x20027664-0x7110; upper=(delta+0x800)>>12; low=delta-(upper<<12)
 return ((upper<<12)|(6<<7)|0x17).to_bytes(4,'little')+(((low&4095)<<20)|(6<<15)|0x67).to_bytes(4,'little')

def jump(source,target):
 # jal zero: clobbers no register
 d=target-source
 if d&1 or not -(1<<20)<=d<(1<<20):raise ValueError('Jump out of range')
 return (((d>>20&1)<<31)|((d>>1&0x3ff)<<21)|((d>>11&1)<<20)|((d>>12&0xff)<<12)|0x6f).to_bytes(4,'little')

def build(stock,out):
 validate_v0113(stock);out.mkdir(parents=True,exist_ok=True)
 from tools import make_home_assets
 header=ROOT/'firmware/home_assets.h';header.write_text(make_home_assets.build(),encoding='utf-8',newline='\n')
 source=ROOT/'firmware/native_screen.c'
 subprocess.run([*tool('clang'),'--target=riscv32-unknown-elf','-march=rv32imc','-mabi=ilp32','-Os','-ffreestanding','-fno-builtin','-fno-stack-protector','-msmall-data-limit=0','-mno-relax','-c',str(source),'-o',str(out/'screen.o')],check=True)
 subprocess.run([*tool('ld.lld'),'-m','elf32lriscv','--entry=render','--defsym=stock_ack=0x2001b8a0','--defsym=stock_fn_hit=0x20011424','--defsym=stock_fn_miss=0x2001150c','--defsym=stock_step_done=0x20012150','--section-start=.text=0x20027664','--section-start=.rodata=0x20029064',str(out/'screen.o'),'-o',str(out/'screen.elf')],check=True)
 base,code,symbols=elf(out/'screen.elf');(out/'screen-code.bin').write_bytes(code)
 if len(code)>0xa000:raise ValueError('Renderer exceeds its retired logo area')
 # render must be first; fail rather than redirect into an assumed symbol.
 if base!=0x20027664 or symbols['render']!=base:raise ValueError('Renderer entry address differs')
 patched=bytearray(stock)
 if patched[0x71c0:0x71c8]!=bytes.fromhex('79 71 06 d6 22 d4 26 d2'):raise ValueError('LCD entry differs')
 patched[0x71c0:0x71c8]=redirect()
 bridge=symbols['clock_bridge']
 if stock[0x1e78c:0x1e790]!=(0x2001be74).to_bytes(4,'little'):raise ValueError('Clock command slot is not the verified unsupported handler')
 patched[0x1e78c:0x1e790]=bridge.to_bytes(4,'little')
 battery_bridge=symbols['battery_bridge']
 if stock[0x1e790:0x1e794]!=(0x2001be74).to_bytes(4,'little'):raise ValueError('Battery diagnostic slot differs')
 patched[0x1e790:0x1e794]=battery_bridge.to_bytes(4,'little')
 if stock[0x1e79c:0x1e7a0]!=(0x2001be74).to_bytes(4,'little'):raise ValueError('Canvas command slot differs')
 patched[0x1e79c:0x1e7a0]=symbols['canvas_bridge'].to_bytes(4,'little')
 for at,old,new in SCREEN_KEY_PATCHES:
  if stock[at:at+4]!=bytes.fromhex(old):raise ValueError(f'Screen key bytes differ at {at:X}')
  patched[at:at+4]=bytes.fromhex(new)
 if stock[0x11400:0x1140c]!=bytes.fromhex('a24581471386450093060001'):raise ValueError('Fn lookup differs')
 patched[0x11400:0x11404]=jump(0x20011400,symbols['fn_lookup'])
 if stock[0x1212c:0x12130]!=bytes.fromhex('03472802'):raise ValueError('Screen step differs')
 patched[0x1212c:0x12130]=jump(0x2001212c,symbols['screen_step'])
 patched[0x27664:0x2ee64]=bytes(0x7800)
 patched[0x2ee64:0x38e64]=bytes(0xa000)
 patched[0x27664:0x27664+len(code)]=code
 patched[-4:]=(zlib.crc32(patched[:-4])^0xffffffff).to_bytes(4,'little')
 target=out/'x68-v0113-pixel-desktop.bin';target.write_bytes(patched)
 # Run the exact C drawing function on Windows with only hardware reads mocked.
 subprocess.run([*tool('clang'),'--target=x86_64-pc-windows-msvc','-DSCREEN_HOST','-Os','-ffreestanding','-fno-builtin','-fno-stack-protector','-c',str(source),'-o',str(out/'screen-host.obj')],check=True)
 subprocess.run([*tool('lld-link'),'/dll','/noentry','/nodefaultlib',str(out/'screen-host.obj'),'/out:'+str(out/'screen-host.dll')],check=True)
 dll=ctypes.CDLL(str((out/'screen-host.dll').resolve()))
 rtc=(ctypes.c_ubyte*9).in_dll(dll,'rtc');rtc[:]=[0,0,0x42,0x35,0x03,0x18,0x07,0x10,0x26]
 dll.render();frame=bytes((ctypes.c_ubyte*30720).in_dll(dll,'framebuffer'))
 im=decode(frame);im.save(out/'native-preview.png');im.resize((800,480),Image.Resampling.NEAREST).save(out/'native-preview-large.png')
 frames=[]
 for sec in (0x42,0x43):
  rtc[2]=sec;dll.render();frames.append(decode(bytes((ctypes.c_ubyte*30720).in_dll(dll,'framebuffer'))).resize((640,384),Image.Resampling.NEAREST))
 frames[0].save(out/'native-preview.gif',save_all=True,append_images=frames[1:],duration=1000,loop=0)
 manifest={'name':'Lavender Quest','version':'0.12.0','built_at':datetime.now().astimezone().isoformat(),'kind':'native_display_renderer','payload_sha256':hashlib.sha256(patched).hexdigest(),'payload_crc':patched[-4:][::-1].hex().upper(),'renderer_sha256':hashlib.sha256(code).hexdigest(),'renderer_bytes':len(code),'hook_hex':redirect().hex(),'clock_bridge':f'{bridge:08X}','battery_bridge':f'{battery_bridge:08X}','battery_diagnostic':'Read-only cached ADC/GPIO/threshold snapshot, command 19 hex, 48 bytes','stock_sha256':hashlib.sha256(stock).hexdigest(),'preview_uses_mock_rtc':True,'charge_logic_changed':False,'custom_image_bank_used_by_default':False,'media_optional':True,'ram_clock_command':'18','live_canvas_command':'1C','screen_keys':'Fn+O previous, Fn+P next','canvas_bridge':f"{symbols['canvas_bridge']:08X}",'battery_badge':'Cached indicator at RAM 80B70, 0..100 only; invalid shows --; no charging status'}
 (out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
 print(json.dumps(manifest));return target,manifest

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stock',type=Path);parser.add_argument('--output',type=Path,default=ROOT/'reports/native-desktop');args=parser.parse_args();build(args.stock.read_bytes(),args.output.resolve())
