"""Shapes of BotW v208 Havok packfiles to triangles / primitives. Offsets = hkClass reflection in the RPX."""
import struct, math
def qrot(q,v):
    x,y,z,w=q; a,b,c=v
    tx,ty,tz=2*(y*c-z*b),2*(z*a-x*c),2*(x*b-y*a)
    return (a+w*tx+y*tz-z*ty, b+w*ty+z*tx-x*tz, c+w*tz+x*ty-y*tx)
class Mesh:
    """out: list of (a,b,c, user, key) ; prims: parametric shapes"""
def compressed_mesh(p,o):
    """-> dict(tris=[(v0,v1,v2)], user=[per tri], filt=[...], quads...)."""
    T=o+0x50
    dom_min,dom_max=p.f(T+0x10,3),p.f(T+0x20,3)
    nkeys,bits,maxkey=p.s32(T+0x30),p.s32(T+0x34),p.u32(T+0x38)
    secs,ns=p.arr(T+0x3C); pr,npr=p.arr(T+0x48); svi,nsvi=p.arr(T+0x54)
    pv,npv=p.arr(T+0x60); sv,nsv=p.arr(T+0x6C); dr,ndr=p.arr(T+0x78)
    hasF,hasU=p.d[o+0x1D],p.d[o+0x1E]
    fp=[p.u32(p.arr(o+0x20)[0]+4*i) for i in range(p.arr(o+0x20)[1])]
    up=[p.u32(p.arr(o+0x2C)[0]+4*i) for i in range(p.arr(o+0x2C)[1])]
    ext=[dom_max[i]-dom_min[i] for i in range(3)]
    res=dict(tris=[],run=[],key=[],fp=fp,up=up,hasF=hasF,hasU=hasU,dom=(dom_min,dom_max),ns=ns,npr=npr,quads=0,custom=0,bad=0,secerr=0.0,bits=bits,nkeys=nkeys,weld=p.d[o+0x1C],radius=p.f(o+0x18,1)[0])
    packed=struct.unpack_from('>%dI'%npv,p.d,pv) if npv else ()
    shared=struct.unpack_from('>%dQ'%nsv,p.d,sv) if nsv else ()
    sidx=struct.unpack_from('>%dH'%nsvi,p.d,svi) if nsvi else ()
    for si in range(ns):
        s=secs+0x60*si
        cp=p.f(s+0x30,6); smin,smax=p.f(s+0x10,3),p.f(s+0x20,3)
        fpv=p.u32(s+0x48); sh=p.u32(s+0x4C); pm=p.u32(s+0x50); rr=p.u32(s+0x54)
        npk,nsh=p.d[s+0x58],p.d[s+0x59]
        page=p.d[s+0x5C]
        vs=[]
        for i in range(npk):
            v=packed[fpv+i]
            vs.append((cp[0]+cp[3]*(v&0x7ff),cp[1]+cp[4]*(v>>11&0x7ff),cp[2]+cp[5]*(v>>22)))
        # shared
        shfirst,shcount=sh>>8,sh&0xff
        for i in range(nsh):
            v=shared[sidx[shfirst+i]]
            vs.append((dom_min[0]+ext[0]*(v&0x1fffff)/0x1fffff,dom_min[1]+ext[1]*(v>>21&0x1fffff)/0x1fffff,dom_min[2]+ext[2]*(v>>42&0x3fffff)/0x3fffff))
        for v in vs:
            for k in range(3): res['secerr']=max(res['secerr'],smin[k]-v[k],v[k]-smax[k])
        runs=[]
        for i in range(rr>>8,(rr>>8)+(rr&0xff)):
            runs.append((p.u32(dr+8*i),p.d[dr+8*i+4],p.d[dr+8*i+5]))
        rv=[None]*256
        for v,a,n in runs:
            for k in range(a,a+n): rv[k]=v
        for i in range(pm&0xff):
            e=pr+4*((pm>>8)+i); a,b,c,d=p.d[e:e+4]
            if (a,b,c,d)==(0xde,0xad,0xde,0xad): res['bad']+=1; continue
            if max(a,b,c,d)>=len(vs) : res['bad']+=1; res.setdefault('badx',[]).append((si,i,a,b,c,d,len(vs),npk,nsh,pm,sh)); continue
            if a==b or (b==c and c!=d): res['custom']+=1; res.setdefault('cust',[]).append((a,b,c,d)); continue
            def put(x,y,z,t):
                res['tris'].append((vs[x],vs[y],vs[z])); res['run'].append(rv[i]); res['key'].append(si<<8|i<<1|t)
            put(a,b,c,0)
            if d!=c: res['quads']+=1; put(a,c,d,1)
    return res
def filter_info(p,body): return p.u32(body+0x10+0x14+8)
def body_transform(p,body):
    m=body+0xE0+0x10
    rot=[p.f(m+16*i,3) for i in range(3)]; pos=p.f(m+0x30,3)   # columns
    return rot,pos

def ivec(q): return q
def mat_of(q):
    cx,cy,cz=qrot(q,(1,0,0)),qrot(q,(0,1,0)),qrot(q,(0,0,1)); return (cx,cy,cz)
IDENT=((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
def xf(R,t,v): return tuple(R[0][i]*v[0]+R[1][i]*v[1]+R[2][i]*v[2]+t[i] for i in range(3))
def hull_from_planes(vs,planes):
    tris=[]; eps=max(1e-3,1e-4*max([abs(c) for v in vs for c in v]+[1]))
    for nx,ny,nz,dd in planes:
        # BotW's planes lie ~0.08 m outside the (convex-radius shrunk) vertices: a face is the farthest vertices.
        top=max(nx*v[0]+ny*v[1]+nz*v[2] for v in vs)
        face=[v for v in vs if nx*v[0]+ny*v[1]+nz*v[2]>=top-eps*4]
        u=[]
        for v in face:
            if not any(sum((v[i]-w[i])**2 for i in range(3))<1e-10 for w in u): u.append(v)
        if len(u)<3: continue
        c=[sum(v[i] for v in u)/len(u) for i in range(3)]
        a=[u[0][i]-c[i] for i in range(3)]
        b=(ny*a[2]-nz*a[1],nz*a[0]-nx*a[2],nx*a[1]-ny*a[0])
        u.sort(key=lambda v: math.atan2(sum((v[i]-c[i])*b[i] for i in range(3)),sum((v[i]-c[i])*a[i] for i in range(3))))
        for i in range(1,len(u)-1): tris.append((u[0],u[i],u[i+1]))
    return tris
def box_tris(h):
    x,y,z=h; V=[(sx*x,sy*y,sz*z) for sx in(-1,1) for sy in(-1,1) for sz in(-1,1)]
    F=[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
    return [t for a,b,c,d in F for t in((V[a],V[b],V[c]),(V[a],V[c],V[d]))]
def frame(d):
    L=math.sqrt(sum(c*c for c in d)) or 1; w=tuple(c/L for c in d)
    h=(1,0,0) if abs(w[0])<.9 else (0,1,0)
    u=(w[1]*h[2]-w[2]*h[1],w[2]*h[0]-w[0]*h[2],w[0]*h[1]-w[1]*h[0]); l=math.sqrt(sum(c*c for c in u)); u=tuple(c/l for c in u)
    v=(w[1]*u[2]-w[2]*u[1],w[2]*u[0]-w[0]*u[2],w[0]*u[1]-w[1]*u[0]); return u,v,w
def rings(rs):
    t=[]
    for a,b in zip(rs,rs[1:]):
        n=len(a)
        for i in range(n):
            j=(i+1)%n; t+=[(a[i],a[j],b[j]),(a[i],b[j],b[i])]
    return t
def revolve(a,b,r,caps,n=12):
    u,v,w=frame([b[i]-a[i] for i in range(3)])
    def ring(c,rad,k): return [tuple(c[i]+w[i]*k+rad*(math.cos(6.283185307*s/n)*u[i]+math.sin(6.283185307*s/n)*v[i]) for i in range(3)) for s in range(n)]
    if caps: rs=[ring(a,r*math.cos(t),-r*math.sin(t)) for t in(1.5707,.9,.45,0)]+[ring(b,r*math.cos(t),r*math.sin(t)) for t in(0,.45,.9,1.5707)]
    else: rs=[ring(a,0,0),ring(a,r,0),ring(b,r,0),ring(b,0,0)]
    return rings(rs)
class Unknown(Exception): pass
def shape(p,o,R=IDENT,t=(0,0,0),S=(1,1,1),out=None,ctx=None,depth=0):
    """Appends (tri, material word or None, filter info or None) to out."""
    if out is None: out=[]
    if depth>12: raise Unknown('depth')
    c=p.virt.get(o); ud=p.u32(o+0xC); ctx=ctx or {}
    def add(ts,u=None,fi=None):
        for tr in ts: out.append((tuple(xf(R,t,(v[0]*S[0],v[1]*S[1],v[2]*S[2])) for v in tr),ud if u is None else u,ctx.get('fi') if fi is None else fi,c))
    ctx.setdefault('count',{}); ctx['count'][c]=ctx['count'].get(c,0)+1
    if c=='hkpBvCompressedMeshShape':
        m=compressed_mesh(p,o); ctx.setdefault('meshes',[]).append(m)
        for tr,run in zip(m['tris'],m['run']):
            u=fi=None
            if run is not None:
                if m['hasU'] and m['up']: u=m['up'][run>>8&0xff]
                if m['hasF'] and m['fp']: fi=m['fp'][run&0xff]
            add([tr],u,fi)
    elif c=='hkpConvexVerticesShape':
        a,n=p.arr(o+0x40); nv=p.s32(o+0x4C); vs=[]
        for i in range(n):
            x=p.f(a+48*i,4);y=p.f(a+48*i+16,4);z=p.f(a+48*i+32,4); vs+=list(zip(x,y,z))
        vs=vs[:nv]; pa,pn=p.arr(o+0x54); pl=[p.f(pa+16*i,4) for i in range(pn)]
        r=p.f(o+0x10,1)[0]
        ctx.setdefault('convex',[]).append((vs,pl,r,p.f(o+0x20,3),p.f(o+0x30,3)))
        add(hull_from_planes(vs,pl))
    elif c=='hkpBoxShape': add(box_tris(p.f(o+0x20,3)))
    elif c=='hkpSphereShape': r=p.f(o+0x10,1)[0]; add(revolve((0,0,-1e-4),(0,0,1e-4),r,True))
    elif c=='hkpCapsuleShape': add(revolve(p.f(o+0x20,3),p.f(o+0x30,3),p.f(o+0x10,1)[0],True))
    elif c=='hkpCylinderShape': add(revolve(p.f(o+0x20,3),p.f(o+0x30,3),p.f(o+0x14,1)[0],False))
    elif c=='hkpListShape':
        a,n=p.arr(o+0x18)
        for i in range(n):
            en=p.u32(o+0x50+4*(i>>5))>>(i&31)&1 if i<256 else 1
            if en: shape(p,p.ptr(a+16*i),R,t,S,out,ctx,depth+1)
    elif c=='hkpConvexTranslateShape':
        q=p.f(o+0x20,3); shape(p,p.ptr(o+0x18),R,xf(R,t,tuple(q[i]*S[i] for i in range(3))),S,out,ctx,depth+1)
    elif c=='hkpConvexTransformShape':
        tr,q,sc=p.f(o+0x20,3),p.f(o+0x30,4),p.f(o+0x40,3); m=mat_of(q)
        if any(abs(s-1)>1e-3 for s in S): raise Unknown('nested scale')
        R2=tuple(tuple(sum(R[k][i]*m[j][k] for k in range(3)) for i in range(3)) for j in range(3))
        shape(p,p.ptr(o+0x18),R2,xf(R,t,tr),sc,out,ctx,depth+1)
    elif c=='hkpStaticCompoundShape':
        a,n=p.arr(o+0x20)
        for i in range(n):
            e=a+0x40*i; tr,q,sc=p.f(e,3),p.f(e+16,4),p.f(e+32,3)
            fl=p.u32(e+12)&0xffffff
            m=mat_of(q); R2=tuple(tuple(sum(R[k][i2]*m[j][k] for k in range(3)) for i2 in range(3)) for j in range(3))
            ctx.setdefault('inst',[]).append((o,i,tr,q,sc,fl,p.u32(e+0x34),p.u32(e+0x38),p.u32(e+0x3C),p.virt.get(p.ptr(e+0x30))))
            if ctx.get('nochild'): continue
            c2=dict(ctx); c2['fi']=p.u32(e+0x34)
            shape(p,p.ptr(e+0x30),R2,xf(R,t,tr),sc,out,c2,depth+1)
            ctx['count']=c2['count']
    else: raise Unknown(c)
    return out
def bodies(p):
    return [o for o,c in sorted(p.virt.items()) if c=='hkpRigidBody']
def body(p,o,ctx=None):
    rot,pos=body_transform(p,o)
    ctx=ctx if ctx is not None else {}; ctx['fi']=filter_info(p,o)
    return shape(p,p.ptr(o+0x10),rot,pos,(1,1,1),None,ctx)
