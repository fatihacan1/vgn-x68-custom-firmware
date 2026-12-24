/* X68 V0113 display-only replacement (Lavender Quest 0.12.0 day/night home).
 * No charger, GPIO, flash or USB writes.
 * The original LCD transport and its ready guard remain in use.
 * Fixed addresses are valid ONLY for the hash-gated V0113 image.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
#include "home_assets.h"
#ifdef SCREEN_HOST
__declspec(dllexport) u8 framebuffer[30720];
__declspec(dllexport) u8 rtc[9];
__declspec(dllexport) u32 tick;
__declspec(dllexport) u8 battery_level;
__declspec(dllexport) u8 os_mode,win_lock;
__declspec(dllexport) u8 media_data[245760];
__declspec(dllexport) u8 params[64];
static u8 read_clock(int reg) { return rtc[reg]; }
#define FB framebuffer
#define PARAM ((const volatile u8 *)params)
#else
#define FB ((volatile u8 *)0x000819e0)
/* Live parameter block (GP - 2B0). Read only here; the app writes it with command 06. */
#define PARAM ((const volatile u8 *)0x00080550)
static u8 read_clock(int reg) { return ((u8 (*)(int))0x2000f4f4)(reg); }
#endif

/* Multi-screen media. Screen mode (parameter 33) 0 is always the Lavender
 * desktop. Modes 1-4 each play their own frames from the existing 8-frame bank
 * (A2000..DE000) when the screen table is present: parameter 45..47 = 'X','S',1,
 * then four entries at 48 + (mode-1)*4: first frame, frame count, period LE16 ms.
 * Without the table, mode 4 keeps the original single-media fields (34, 42-43).
 * 0.12.0 table: 45 = 'Y', 46/47 = Fn cells for previous/next (0 = default;
 * bit 7 of 46 = Turkish day and month names), same entries at 48. The 0.10.0
 * marker 'X','S',1 is still read, with default keys. Bit 7 of 47 = keep the
 * screen on while the computer sleeps. Entry FF,00 = screen removed.
 * Stock V0113 code never reads parameters 45..63 (static scan of every
 * gp-relative, ADDIGP-based and absolute access). Any invalid or empty entry
 * shows the desktop instead, so a bad table can never point outside the bank. */
static inline __attribute__((always_inline)) int media_slot(unsigned *first,unsigned *count,unsigned *period) {
 unsigned mode=PARAM[33];
 if(mode<1 || mode>4)return 0;
 if(PARAM[45]=='Y' || (PARAM[45]=='X' && PARAM[46]=='S' && PARAM[47]==1)){
  const volatile u8 *entry=PARAM+48+(mode-1)*4;
  *first=entry[0];*count=entry[1];*period=entry[2]|((unsigned)entry[3]<<8);
 }else if(mode==4){
  *first=0;*count=PARAM[34];*period=PARAM[42]|((unsigned)PARAM[43]<<8);
 }else return 0;
 return *count>=1 && *first<8 && *count<=8-*first && *period>=50 && *period<=5000;
}

static void pixel(int x,int y,unsigned color) {
 if ((unsigned)x>=160 || (unsigned)y>=96) return;
 unsigned n=(unsigned)(y*160+x)*2;
 FB[n]=(u8)(color>>8); FB[n+1]=(u8)color;
}
static unsigned region(int x,int y) {
 unsigned n=(unsigned)(y*160+x);
 return (scene_map[n/2]>>(n&1?0:4))&15;
}
/* Sky objects stay behind the hills. */
static void sky(int x,int y,unsigned color) {
 if((unsigned)x<160 && (unsigned)y<96 && region(x,y)<4)pixel(x,y,color);
}
static void box(int x,int y,int x2,int y2,unsigned color) {
 for(;y<=y2;y++)for(int i=x;i<=x2;i++)pixel(i,y,color);
}
static void letter(const u16 *rows,int count,int x,int y,unsigned color) {
 for(int row=0;row<count;row++)for(int col=0;col<16;col++)if(rows[row]&(32768u>>col))pixel(x+col,y+row,color);
}
static int spell_small(int index,int x,int base,unsigned color,int shadow) {
 if(shadow)letter(small_glyphs+index*12,12,x,base-8,SHADOW_C);
 letter(small_glyphs+index*12,12,x-1,base-9,color);return x+small_steps[index];
}
static int spell_date(int index,int x) {
 letter(date_glyphs+index*20,20,x,37,SHADOW_C);letter(date_glyphs+index*20,20,x-1,36,INK_C);return x+date_steps[index];
}
static int spell_word(int word,int x) {
 for(int i=0;i<3;i++)x=spell_date(date_words[word*3+i],x);
 return x;
}
static void big(int index,int center) {
 for(int pass=0;pass<2;pass++)for(int row=0;row<32;row++){
  u32 bits=big_glyphs[index*32+row];
  for(int col=0;col<22;col++)if(bits&(1u<<(21-col)))pixel(center-11+col+1-pass,6+row+1-pass,pass?INK_C:SHADOW_C);
 }
}
static void sprite(int index,int x,int y,int behind) {
 for(int row=0;row<17;row++)for(int col=0;col<17;col++){
  unsigned n=(unsigned)(row*17+col),value=(sprites[index*145+n/2]>>(n&1?0:4))&15;
  if(value){if(behind)sky(x+col,y+row,sprite_colours[value]);else pixel(x+col,y+row,sprite_colours[value]);}
 }
}
struct moment {unsigned second,minute,hour,weekday,day,month,twelve,mac,locked,level,phase,turkish;};
/* The whole scene; identical to standalone() in x68/pages.py, pixel by pixel. */
static __attribute__((noinline)) void draw_home(const struct moment *m) {
 unsigned hour=m->hour,phase=m->phase;
 int night=hour<6 || hour>=20,part=night?0:hour<9?1:hour<17?2:3;
 const u16 *colors=skies+part*8;
 for(unsigned i=0;i<15360;i++){
  unsigned c=colors[(scene_map[i/2]>>(i&1?0:4))&7];FB[i*2]=(u8)(c>>8);FB[i*2+1]=(u8)c;
 }
 unsigned quarter=hour*4+m->minute/15;int cx=sky_path[quarter*2],cy=sky_path[quarter*2+1];
 if(night)for(unsigned i=0;i<26;i++){
  int x=(int)((i*61+7)%160),y=(int)((i*37+3)%56);
  if(x>112 || y<8)sky(x,y,(i+phase/3)%7?INK_C:TWINKLE_C);
 }
 sprite(night?11:10,cx-8,cy-8,1);
 if(!night)for(int i=0;i<2;i++){
  int x=(int)((phase/6+(unsigned)i*96)%200)-30,y=i?59:56;unsigned c=part==2?CLOUD_DAY_C:CLOUD_C;
  for(int n=0;n<=22;n++)for(int r=3;r<=5;r++)sky(x+n,y+r,c);
  for(int n=5;n<=14;n++)for(int r=0;r<=3;r++)sky(x+n,y+r,c);
 }
 unsigned shown=hour;
 if(m->twelve){shown=hour%12;if(!shown)shown=12;}
 big((int)(shown/10),15);big((int)(shown%10),32);
 if(!(m->second&1))big(10,45);
 big((int)(m->minute/10),57);big((int)(m->minute%10),74);
 int x=85;unsigned pair[2]={m->second/10,m->second%10};
 for(int i=0;i<2;i++){
  const u16 *rows=second_glyphs+pair[i]*20;
  letter(rows,20,x,20,SHADOW_C);letter(rows,20,x-1,19,GOLD_C);x+=second_steps[pair[i]];
 }
 if(m->twelve)spell_small(11,spell_small(hour>=12?12:10,85,22,INK_C,1),22,INK_C,1);
 x=9;if(m->day>=10)x=spell_date((int)(m->day/10),x);
 x=spell_date((int)(m->day%10),x)+DATE_SPACE;
 x=spell_word((int)(m->month-1+(m->turkish?12:0)),x)+DATE_SPACE;
 spell_word((int)(24+m->weekday-1+(m->turkish?7:0)),x);
 sprite(m->mac?7:6,133,1,0);sprite(m->locked?9:8,146,1,0);
 if(hour<6){
  int lift=(int)(phase/3%3);
  sprite(5,124,64,0);spell_small(13,143,63-lift,INK_C,0);spell_small(13,149,56-lift,DIM_C,0);
 }else{
  int walk=(int)(phase/2%232)-116;if(walk<0)walk=-walk;
  unsigned step=phase%24?(phase&3?phase&3:4):0;
  sprite((int)step,14+walk,64,0);
 }
 box(7,87,107,90,SHADOW_C);box(7,87,7+(int)(m->second*100/59),90,GOLD_C);
 if(m->level>=1 && m->level<=100){
  box(116,85,127,85,INK_C);box(116,91,127,91,INK_C);box(116,85,116,91,INK_C);box(127,85,127,91,INK_C);box(128,87,128,89,INK_C);
  box(118,87,118+(int)(m->level*7/100),89,MINT_C);
  x=132;if(m->level==100)x=spell_small(1,x,92,INK_C,1);
  if(m->level>=10)x=spell_small((int)(m->level/10%10),x,92,INK_C,1);
  spell_small((int)(m->level%10),x,92,INK_C,1);
 }
}
static unsigned plain(unsigned bcd,unsigned low,unsigned high) {
 unsigned value=(bcd>>4)*10+(bcd&15);return value<low?low:value>high?high:value;
}
/* A clock without a year: late at night the date still moves on. February has
 * 28 days here; the next sync from the computer corrects a leap day. */
static void next_day(struct moment *m) {
 static const u8 lengths[12]={31,28,31,30,31,30,31,31,30,31,30,31};
 m->weekday=m->weekday%7+1;
 if(++m->day>lengths[m->month-1]){m->day=1;m->month=m->month%12+1;}
}

#ifndef SCREEN_HOST
/* Live canvas (0.11.0). While a computer keeps committing frames it owns the
 * framebuffer; the firmware only keeps time. No new RAM is claimed: the marker
 * byte that holds 164|phase for the desktop holds the remaining live seconds
 * (1..120) instead, and is counted down by the software clock. When the
 * computer goes quiet the desktop returns by itself with the right time. */
#define SNAPSHOT ((volatile u8 *)0x00080d8c)
#define CLOCK_CACHE ((volatile u8 *)0x00080b80)
#define NOW (*(volatile u32 *)0x80140200)
#define LIVE_MAX 120
static inline __attribute__((always_inline)) unsigned live_seconds(void) {
 unsigned value=SNAPSHOT[6];return value<=LIVE_MAX?value:0;
}
static __attribute__((noinline)) void clock_restart(void) {
 const volatile u8 *param=(const volatile u8 *)0x00080573;
 for(unsigned i=0;i<6;i++)SNAPSHOT[i]=param[i];
 *(volatile u32 *)CLOCK_CACHE=NOW;
 CLOCK_CACHE[4]=0;CLOCK_CACHE[5]=0;CLOCK_CACHE[6]=0;
}
/* Adds whole elapsed seconds to the software clock and returns how many. */
static __attribute__((noinline)) u32 clock_advance(void) {
 /* Previous first: a timer value older than it would wrap to 268 seconds. */
 u32 previous=*(volatile u32 *)CLOCK_CACHE;
 u32 steps=(NOW-previous)/16000000;
 if(steps){
  u32 elapsed=(u32)CLOCK_CACHE[4]|((u32)CLOCK_CACHE[5]<<8)|((u32)CLOCK_CACHE[6]<<16);
  elapsed=(elapsed+steps)&0xffffff;
  *(volatile u32 *)CLOCK_CACHE=previous+steps*16000000;
  CLOCK_CACHE[4]=(u8)elapsed;CLOCK_CACHE[5]=(u8)(elapsed>>8);CLOCK_CACHE[6]=(u8)(elapsed>>16);
 }
 return steps;
}
#endif
#ifndef SCREEN_HOST
/* Stock V0113 sleeps 8 s after the USB host does, but leaves the LCD backlight
 * (PE1) on. Turn it off after 3 s and on again when the host is back. Uses the
 * stock's own signals: 80D97 USB configured, 8010080F bit 7 bus suspended,
 * 80D84 last active time, 80CFE long suspend. Parameter 47 bit 7 keeps it on.
 * Port E also drives the key matrix from an interrupt, hence the short lock. */
static __attribute__((noinline)) void sleep_light(void) {
 if(!*(volatile u8 *)0x00080d97)return;
 volatile u8 *port=(volatile u8 *)0x80140323;
 int dark=0;
 if((*(volatile u8 *)0x8010080f&128) && !(PARAM[45]=='Y' && PARAM[47]&128)){
  u32 active=*(volatile u32 *)0x00080d84;
  dark=*(volatile u8 *)0x00080cfe || (active && (int)(NOW-active)>=48000000);
 }
 if(dark==!(*port&2))return;
 u32 state;
 __asm__ volatile("csrrci %0,mstatus,8":"=r"(state)::"memory");
 *port=(u8)(dark?*port&~2:*port|2);
 __asm__ volatile("csrs mstatus,%0"::"r"(state&8):"memory");
}
#endif
#ifdef SCREEN_HOST
__declspec(dllexport)
#endif
void render(void) {
#ifndef SCREEN_HOST
 sleep_light();
 /* Original routine sends a pending framebuffer through the original LCD bus. */
 /* In original screen mode 0 the transport also requires this display request
  * flag. Retain the transport's own clearing/ready behavior, rather than
  * allowing the first pending image to block every subsequent redraw. */
 if (*(volatile u8 *)0x00080c9a & 128)
  *(volatile u8 *)0x00080d20 |= 16;
 ((void (*)(void))0x00006eac)();
 if (*(volatile u8 *)0x00080cf1) return;
 if (*(volatile u8 *)0x00080c9a & 128) return;
 unsigned live=live_seconds();
 if(live){
  u32 now=NOW,steps=clock_advance();
  /* Expired: any desktop marker with a stale phase redraws on the next call. */
  if(steps)SNAPSHOT[6]=(u8)(live>steps?live-steps:(164|((now/4000000+1)&3)));
  *(volatile u8 *)0x00080d82=0;
  return;
 }
 /* Screens 1-4 play their own media slot; screen 0, and any empty slot, uses
  * the Lavender desktop. Physical flash reads use the stock callback. */
 unsigned first,count,period;
 if(media_slot(&first,&count,&period)){
  unsigned frame=first+(*(volatile u32 *)0x80140200/(period*16000))%count;
  if(*(volatile u8 *)0x00080d82==212 && *(volatile u8 *)0x00080d49==frame)return;
  void (*read_flash)(u32,u32,volatile u8 *)=*(void (**)(u32,u32,volatile u8 *))0x00000bb4;
  read_flash(0x000a2000+frame*30720,30720,FB);
  *(volatile u8 *)0x00080d49=(u8)frame;*(volatile u8 *)0x00080d82=212;
  *(volatile u8 *)0x00080c9a|=128;return;
 }
 *(volatile u8 *)0x00080d82=0;
#endif
#ifdef SCREEN_HOST
 unsigned first,count,period;
 if(media_slot(&first,&count,&period)){
  unsigned frame=first+(tick/(period*16000))%count;
  for(unsigned i=0;i<30720;i++)FB[i]=media_data[frame*30720+i];return;
 }
 struct moment m;
 m.second=plain(read_clock(2),0,59);m.minute=plain(read_clock(3),0,59);m.hour=plain(read_clock(4)&63,0,23);
 m.day=plain(read_clock(5),1,31);m.weekday=plain(read_clock(6),1,7);m.month=plain(read_clock(7)&31,1,12);
 m.twelve=read_clock(4)&128;m.mac=os_mode;m.locked=win_lock;m.level=battery_level;m.phase=tick/4000000;
#else
 /* Retired native RTC/current and previous-clock caches, not new RAM: an
  * independently ticking software clock from explicitly synced parameters and
  * the running 16 MHz MCU system timer. No RTC/GPIO writes. */
 volatile u8 *snapshot=SNAPSHOT;
 const volatile u8 *param=(const volatile u8 *)0x00080573;
 u32 now=NOW,phase=now/4000000;
 int reset=(snapshot[6]&252)!=164;
 for(unsigned i=0;i<6;i++) if(snapshot[i]!=param[i])reset=1;
 if(!reset && (snapshot[6]&3)==(phase&3) &&
    now-*(volatile u32 *)CLOCK_CACHE<16000000)return;
 if(reset)clock_restart();
 snapshot[6]=(u8)(164|(phase&3));
 clock_advance();
 u32 total=(u32)CLOCK_CACHE[4]|((u32)CLOCK_CACHE[5]<<8)|((u32)CLOCK_CACHE[6]<<16);
 struct moment m;
 total+=plain(snapshot[2]&127,0,23)*3600+plain(snapshot[1],0,59)*60+plain(snapshot[0],0,59);
 m.second=total%60;m.minute=total/60%60;m.hour=total/3600%24;
 m.weekday=plain(snapshot[3],1,7);m.day=plain(snapshot[4],1,31);m.month=plain(snapshot[5],1,12);
 for(u32 days=total/86400;days;days--)next_day(&m);
 m.twelve=snapshot[2]&128; /* Hour bit 7 selects the 12-hour display. */
 /* Live Fn state: action 43 writes parameter 1B, action 04 toggles 15. */
 m.mac=*(volatile u8 *)0x0008056b;m.locked=*(volatile u8 *)0x00080565;
 m.level=*(volatile u8 *)0x00080b70;m.phase=phase;
#endif
 m.turkish=PARAM[45]=='Y' && PARAM[46]&128;
 draw_home(&m);
#ifndef SCREEN_HOST
 *(volatile u8 *)0x00080c9a |= 128;
#endif
}

#ifndef SCREEN_HOST
/* Read-only diagnostic snapshot. Exact addresses come from the original ADC
 * routine and battery report. Reads cached samples; never initiates ADC, writes
 * GPIO, changes charge controls, calibrates or guesses battery voltage. */
__attribute__((used,noinline)) void battery_diagnostic(volatile u8 *packet) {
 if(packet[0]!=4 || packet[3]!=25 || packet[4]!=48 || packet[5] || packet[6] || packet[7]){packet[7]=255;return;}
 volatile u8 *out=packet+8;
 out[0]='X';out[1]='B';out[2]='D';out[3]=1;
 out[4]=*(volatile u8 *)0x80b70;out[5]=*(volatile u8 *)0x808d3;
 out[6]=*(volatile u8 *)0x80140320;out[7]=*(volatile u8 *)0x80140310;
 out[8]=*(volatile u8 *)0x80d01;out[9]=*(volatile u8 *)0x80c9c;
 out[10]=*(volatile u8 *)0x80d30;out[11]=*(volatile u8 *)0x80d31;
 for(unsigned i=0;i<16;i++)out[12+i]=((volatile u8 *)0x80d9c)[i];
 for(unsigned i=0;i<10;i++)out[28+i]=((volatile u8 *)0x1130)[i];
 for(unsigned i=0;i<4;i++)out[38+i]=((volatile u8 *)0x80d40)[i];
 u32 now=*(volatile u32 *)0x80140200;
 for(unsigned i=0;i<4;i++)out[42+i]=(u8)(now>>(8*i));
 out[46]=*(volatile u8 *)0x80bfe;out[47]=*(volatile u8 *)0x80cfd;
}
__attribute__((used,naked)) void battery_bridge(void) {
 __asm__ volatile(
 "addi sp,sp,-64\n"
 "sw ra,0(sp)\n sw t0,4(sp)\n sw t1,8(sp)\n sw t2,12(sp)\n"
 "sw a0,16(sp)\n sw a1,20(sp)\n sw a2,24(sp)\n sw a3,28(sp)\n"
 "sw a4,32(sp)\n sw a5,36(sp)\n sw a6,40(sp)\n sw a7,44(sp)\n"
 "sw t3,48(sp)\n sw t4,52(sp)\n sw t5,56(sp)\n sw t6,60(sp)\n"
 "mv a0,s0\n call battery_diagnostic\n"
 "lw ra,0(sp)\n lw t0,4(sp)\n lw t1,8(sp)\n lw t2,12(sp)\n"
 "lw a0,16(sp)\n lw a1,20(sp)\n lw a2,24(sp)\n lw a3,28(sp)\n"
 "lw a4,32(sp)\n lw a5,36(sp)\n lw a6,40(sp)\n lw a7,44(sp)\n"
 "lw t3,48(sp)\n lw t4,52(sp)\n lw t5,56(sp)\n lw t6,60(sp)\n"
 "addi sp,sp,64\n j stock_ack\n"
 );
}
/* Report 04 / command 18: exact six-byte RAM-only clock update. The bridge
 * preserves every caller-saved register expected by the original dispatcher,
 * then rejoins its existing ACK path. No flash-dirty flag or RTC write. */
__attribute__((used,noinline)) void clock_command(volatile u8 *packet) {
 int valid=packet[0]==4 && packet[3]==24 && packet[4]==6 &&
           packet[5]==0 && packet[6]==0 && packet[7]==0;
 const u8 maximum[6]={59,59,23,7,31,12};
 for(unsigned i=0;i<6;i++){
  unsigned b=packet[8+i];if(i==2)b&=127;
  unsigned value=(b>>4)*10+(b&15);
  if((b&15)>9 || (b>>4)>9 || value>maximum[i] || (i>=3 && value==0))valid=0;
 }
 if(!valid){packet[7]=255;return;}
 volatile u8 *param=(volatile u8 *)0x00080573;
 for(unsigned i=0;i<6;i++)param[i]=packet[8+i];
 /* The live canvas keeps its frame; the desktop redraws from scratch. */
 if(live_seconds())clock_restart();
 else *(volatile u8 *)0x00080d92=0;
}
__attribute__((used,naked)) void clock_bridge(void) {
 __asm__ volatile(
 "addi sp,sp,-64\n"
 "sw ra,0(sp)\n sw t0,4(sp)\n sw t1,8(sp)\n sw t2,12(sp)\n"
 "sw a0,16(sp)\n sw a1,20(sp)\n sw a2,24(sp)\n sw a3,28(sp)\n"
 "sw a4,32(sp)\n sw a5,36(sp)\n sw a6,40(sp)\n sw a7,44(sp)\n"
 "sw t3,48(sp)\n sw t4,52(sp)\n sw t5,56(sp)\n sw t6,60(sp)\n"
 "mv a0,s0\n call clock_command\n"
 "lw ra,0(sp)\n lw t0,4(sp)\n lw t1,8(sp)\n lw t2,12(sp)\n"
 "lw a0,16(sp)\n lw a1,20(sp)\n lw a2,24(sp)\n lw a3,28(sp)\n"
 "lw a4,32(sp)\n lw a5,36(sp)\n lw a6,40(sp)\n lw a7,44(sp)\n"
 "lw t3,48(sp)\n lw t4,52(sp)\n lw t5,56(sp)\n lw t6,60(sp)\n"
 "addi sp,sp,64\n"
 /* Direct JAL x0 avoids clobbering a just-restored temporary register. */
 "j stock_ack\n"
 );
}
/* Report 04 / command 1C hex: live canvas. RAM and the framebuffer only; no
 * flash, GPIO or USB register writes. Byte 7 selects the operation:
 *  0 raw RGB565 pixels        1 runs of (count, colour high, colour low)
 *  2 two colours, 1 bit/pixel 3 four colours, 2 bits/pixel
 *    Bytes 5-6 are the first pixel (row*160+column, little endian).
 * 16 commit: byte 8 = seconds (1..120) the frame stays without a new commit.
 *    Reply: screen mode, Mac flag, Windows-key lock, previous live seconds.
 * 17 release: back to the desktop now.
 * 18 read the 48 GPIO register bytes 80140300..8014032F. Read only.
 * 19 read 24 pixels of the framebuffer from the first pixel. Read only.
 * Every packet is checked completely before the first pixel is written. */
static inline __attribute__((always_inline)) void put(unsigned at,unsigned high,unsigned low) {
 FB[at*2]=(u8)high;FB[at*2+1]=(u8)low;
}
__attribute__((used,noinline)) void canvas_command(volatile u8 *packet) {
 unsigned size=packet[4],mode=packet[7],at=packet[5]|((unsigned)packet[6]<<8),count=0;
 volatile u8 *data=packet+8;
 if(packet[0]!=4 || packet[3]!=28 || size>56)goto bad;
 if(mode<=3){
  if(mode==0){if(!size || size&1)goto bad;count=size/2;}
  else if(mode==1){
   if(!size || size%3)goto bad;
   for(unsigned i=0;i<size;i+=3){if(!data[i])goto bad;count+=data[i];}
  }else{
   unsigned header=mode==2?4:8;
   if(size<=header)goto bad;
   count=(size-header)*(mode==2?8:4);
  }
  if(at+count>15360 || !live_seconds())goto bad;
  if(mode==0)for(unsigned i=0;i<size;i+=2)put(at++,data[i],data[i+1]);
  else if(mode==1)for(unsigned i=0;i<size;i+=3)for(unsigned n=data[i];n;n--)put(at++,data[i+1],data[i+2]);
  else{
   unsigned bits=mode==2?1:2,header=mode==2?4:8;
   for(unsigned i=header;i<size;i++)for(int shift=8-(int)bits;shift>=0;shift-=(int)bits){
    unsigned index=((data[i]>>shift)&(mode==2?1:3))*2;put(at++,data[index],data[index+1]);
   }
  }
  return;
 }
 if(mode==19 && size==48 && at<=15360-24){
  for(unsigned i=0;i<48;i++)data[i]=FB[at*2+i];
  return;
 }
 if(at)goto bad;
 if(mode==16 && size==4 && data[0]>=1 && data[0]<=LIVE_MAX){
  unsigned previous=live_seconds(),seconds=data[0];
  if(!previous && (SNAPSHOT[6]&252)!=164)clock_restart();
  SNAPSHOT[6]=(u8)seconds;
  *(volatile u8 *)0x00080c9a|=128;
  data[0]=PARAM[33];data[1]=PARAM[27];data[2]=PARAM[21];data[3]=(u8)previous;
  return;
 }
 if(mode==17 && size==4){
  if(live_seconds())SNAPSHOT[6]=(u8)(164|((NOW/4000000+1)&3));
  return;
 }
 if(mode==18 && size==48){
  for(unsigned i=0;i<48;i++)data[i]=((volatile u8 *)0x80140300)[i];
  return;
 }
bad:
 /* Same error mark as the other commands: the reply header no longer matches. */
 packet[7]=255;
}
__attribute__((used,naked)) void canvas_bridge(void) {
 __asm__ volatile(
 "addi sp,sp,-64\n"
 "sw ra,0(sp)\n sw t0,4(sp)\n sw t1,8(sp)\n sw t2,12(sp)\n"
 "sw a0,16(sp)\n sw a1,20(sp)\n sw a2,24(sp)\n sw a3,28(sp)\n"
 "sw a4,32(sp)\n sw a5,36(sp)\n sw a6,40(sp)\n sw a7,44(sp)\n"
 "sw t3,48(sp)\n sw t4,52(sp)\n sw t5,56(sp)\n sw t6,60(sp)\n"
 "mv a0,s0\n call canvas_command\n"
 "lw ra,0(sp)\n lw t0,4(sp)\n lw t1,8(sp)\n lw t2,12(sp)\n"
 "lw a0,16(sp)\n lw a1,20(sp)\n lw a2,24(sp)\n lw a3,28(sp)\n"
 "lw a4,32(sp)\n lw a5,36(sp)\n lw a6,40(sp)\n lw a7,44(sp)\n"
 "lw t3,48(sp)\n lw t4,52(sp)\n lw t5,56(sp)\n lw t6,60(sp)\n"
 "addi sp,sp,64\n"
 /* Direct JAL x0 avoids clobbering a just-restored temporary register. */
 "j stock_ack\n"
 );
}
/* Previous/next screen, replacing the stock step at 2001212C (a6 = parameters,
 * t3 = 0 for previous). A removed screen (table entry FF,00) is skipped; screen 0
 * always exists. Only a4/a5 change, as in the stock code. */
__attribute__((used,naked)) void screen_step(void) {
 __asm__ volatile(
 "addi sp,sp,-16\n sw t0,0(sp)\n sw t1,4(sp)\n lbu a5,33(a6)\n"
 "1: beqz t3,2f\n addi a5,a5,1\n li a4,4\n bgeu a4,a5,4f\n li a5,0\n j 5f\n"
 "2: beqz a5,3f\n li a4,5\n bltu a5,a4,6f\n"
 "3: li a5,5\n"
 "6: addi a5,a5,-1\n beqz a5,5f\n"
 "4: lbu a4,45(a6)\n li t0,0x59\n bne a4,t0,5f\n"
 "slli t1,a5,2\n add t1,t1,a6\n lbu a4,44(t1)\n li t0,255\n bne a4,t0,5f\n"
 "lbu a4,45(t1)\n beqz a4,1b\n"
 "5: sb a5,33(a6)\n lw t0,0(sp)\n lw t1,4(sp)\n addi sp,sp,16\n j stock_step_done\n"
 );
}
/* Fn shortcut lookup, replacing the stock table search at 20011400 (all callers
 * enter there). Same registers and same two exits; only the key that switches
 * screens is translated first: with 'Y' in parameter 45, 46 (low 7 bits) = physical cell
 * for "previous" and 47 = "next"; otherwise, or 0, the defaults O (29) and P (2A). A default key that was moved
 * elsewhere matches nothing, so it types normally. Reads flash and RAM only. */
__attribute__((used,naked)) void fn_lookup(void) {
 __asm__ volatile(
 "addi sp,sp,-16\n sw t0,0(sp)\n sw t1,4(sp)\n"
 "lw a1,24(sp)\n mv t1,a4\n"
 "lui t0,0x80\n addi t0,t0,0x550\n"
 "li a3,0\n li a2,0\n lbu a5,45(t0)\n addi a5,a5,-0x59\n bnez a5,1f\n"
 "lbu a3,46(t0)\n andi a3,a3,0x7f\n lbu a2,47(t0)\n andi a2,a2,0x7f\n"
 "1: bnez a3,10f\n li a3,0x29\n"
 "10: bnez a2,2f\n li a2,0x2a\n"
 "2: beq a4,a3,3f\n beq a4,a2,4f\n"
 "li a5,0x29\n beq a4,a5,5f\n li a5,0x2a\n beq a4,a5,5f\n j 6f\n"
 "3: li t1,0x29\n j 6f\n"
 "4: li t1,0x2a\n j 6f\n"
 "5: li t1,0xff\n"
 "6: li a5,0\n addi a2,a1,4\n lbu a3,0(a1)\n li t0,31\n"
 "7: beq a3,t1,8f\n addi a5,a5,1\n beq a5,t0,9f\n"
 "lbu a3,0(a2)\n addi a2,a2,4\n j 7b\n"
 "8: mv a3,a4\n lw t0,0(sp)\n lw t1,4(sp)\n addi sp,sp,16\n j stock_fn_hit\n"
 "9: lw t0,0(sp)\n lw t1,4(sp)\n addi sp,sp,16\n j stock_fn_miss\n"
 );
}
#endif
