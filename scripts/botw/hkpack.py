"""Pure Python reader for BotW Wii U (big endian, 4-byte pointer) Havok 2014.2.0-r1 packfiles."""
import struct
MAGIC=0x57E0E057
class Pack:
    def __init__(s,d,base=0):
        s.base=base
        if struct.unpack_from('>I',d,base)[0]!=MAGIC: raise ValueError('not a packfile')
        s.ver=struct.unpack_from('>I',d,base+12)[0]; s.layout=d[base+16:base+20]
        s.version=d[base+0x28:base+0x38].split(b'\xff')[0].split(b'\0')[0].decode()
        s.cont_sec,s.cont_off,s.cn_sec,s.cn_off=struct.unpack_from('>4I',d,base+0x18)
        if s.ver!=11 or s.layout!=b'\x04\0\0\x01': raise ValueError('layout %r'%s.layout)
        so=struct.unpack_from('>H',d,base+0x3e)[0]
        at=base+0x40+(so if so!=0xffff else 0)
        s.sec=[]
        for i in range(3):
            n=d[at:at+19].split(b'\0')[0].decode(); s.sec.append((n,)+struct.unpack_from('>7I',d,at+20)); at+=0x40
        n,a,lf,gf,vf,ex,im,end=s.sec[0]; s.names={}
        p=base+a; stop=base+a+lf
        while p+5<stop and d[p+4]==9:
            q=d.index(b'\0',p+5); s.names[p+5-base-a]=d[p+5:q].decode(); p=q+1
        n,a,lf,gf,vf,ex,im,end=s.sec[2]
        s.size=a+end; D=base+a; s.d=bytearray(d[D:D+lf]); s.raw=d
        s.local={};s.globl={};s.virt={}
        for p in range(D+lf,D+gf-7,8):
            x,y=struct.unpack_from('>2I',d,p)
            if x!=0xffffffff: s.local[x]=y
        for p in range(D+gf,D+vf-11,12):
            x,sc,y=struct.unpack_from('>3I',d,p)
            if x!=0xffffffff: assert sc==2; s.globl[x]=y
        for p in range(D+vf,D+ex-11,12):
            x,sc,y=struct.unpack_from('>3I',d,p)
            if x!=0xffffffff: assert sc==0; s.virt[x]=s.names[y]
    def u32(s,o): return struct.unpack_from('>I',s.d,o)[0]
    def s32(s,o): return struct.unpack_from('>i',s.d,o)[0]
    def u16(s,o): return struct.unpack_from('>H',s.d,o)[0]
    def f(s,o,n): return struct.unpack_from('>%df'%n,s.d,o)
    def ptr(s,o): return s.globl.get(o,s.local.get(o))
    def arr(s,o):
        n=s.u32(o+4); p=s.ptr(o)
        return (p,n) if n and p is not None else (0,0)
    def cstr(s,o):
        p=s.ptr(o)
        return None if p is None else bytes(s.d[p:s.d.index(b'\0',p)]).decode()
    @property
    def root(s): return s.cont_off
