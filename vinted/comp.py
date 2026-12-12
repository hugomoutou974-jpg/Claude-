import cv2, numpy as np
W,H=1200,1600
def fabric(seed=7):
    r=np.random.default_rng(seed)
    base=np.full((H,W),0.80,np.float32)
    # fine weave
    n=r.normal(0,1,(H,W)).astype(np.float32)
    weave=cv2.GaussianBlur(n,(0,0),0.7)*0.012
    yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
    weave+=0.006*np.sin(xx*1.9)*np.sin(yy*1.9+0.5)
    # linen threads: irregular horizontal and vertical slubs
    hz=cv2.resize(r.normal(0,1,(H,W//40)).astype(np.float32),(W,H),interpolation=cv2.INTER_LINEAR)
    vt=cv2.resize(r.normal(0,1,(H//40,W)).astype(np.float32),(W,H),interpolation=cv2.INTER_LINEAR)
    weave+=0.010*hz+0.010*vt
    # gentle soft undulation
    lo=cv2.resize(r.normal(0,1,(8,6)).astype(np.float32),(W,H),interpolation=cv2.INTER_CUBIC)
    lo=cv2.GaussianBlur(lo,(0,0),60)*0.012
    # light gradient top-left + vignette
    g=0.02*(1-(xx/W*0.4+yy/H*0.6))
    v=((xx-W/2)/W)**2+((yy-H/2)/H)**2
    L=base+weave+lo+g-0.06*v
    rgb=np.stack([L*0.985,L*0.99,L*1.0],-1)  # neutral, very slightly cool gray
    return np.clip(rgb,0,1)
from concrete import concrete
BG=concrete()

def wb(img,mask):
    f=img.astype(np.float32)/255
    bgpx=f[(mask<0.05)]
    lum=bgpx.mean(1); sel=bgpx[lum>np.percentile(lum,70)]
    ref=np.median(sel,0); gain=ref.mean()/ref
    gain=1+(gain-1)*0.7
    return np.clip(f*gain,0,1), gain

def tone(f,m):
    lab=cv2.cvtColor((f*255).astype(np.uint8),cv2.COLOR_RGB2LAB)
    L=lab[...,0]
    cl=cv2.createCLAHE(clipLimit=1.4,tileGridSize=(8,8)).apply(L)
    L2=(0.5*L+0.5*cl).astype(np.float32)
    # lift shadows inside garment
    Ln=L2/255; Ln=Ln+0.18*(1-Ln)*(1-Ln)*Ln*2
    lab[...,0]=np.clip(Ln*255*1.04,0,255).astype(np.uint8)
    out=cv2.cvtColor(lab,cv2.COLOR_LAB2RGB).astype(np.float32)/255
    bl=cv2.GaussianBlur(out,(0,0),1.2); out=np.clip(out+0.6*(out-bl),0,1)  # sharpen
    return out

def make(name,rot=0,fill=0.84,hfill=None,angle=0,suffix=''):
    img=cv2.cvtColor(cv2.imread(f'in/{name}.jpg'),cv2.COLOR_BGR2RGB)
    m=cv2.imread(f'mask/{name}.png',0).astype(np.float32)/255
    if rot: img=np.ascontiguousarray(np.rot90(img,rot)); m=np.ascontiguousarray(np.rot90(m,rot))
    f,g=wb(img,m); print(name,'gain',g)
    f=tone(f,m)
    if angle:
        h0,w0=m.shape; D=int(np.hypot(h0,w0))+4
        T=cv2.getRotationMatrix2D((w0/2,h0/2),angle,1.0); T[0,2]+=(D-w0)/2; T[1,2]+=(D-h0)/2
        f=cv2.warpAffine(f.astype(np.float32),T,(D,D),flags=cv2.INTER_CUBIC); m=cv2.warpAffine(m,T,(D,D),flags=cv2.INTER_LINEAR)
    m=cv2.erode(m,np.ones((3,3)),1); m=cv2.GaussianBlur(m,(0,0),0.8)
    ys,xs=np.where(m>0.5); y0,y1,x0,x1=ys.min(),ys.max(),xs.min(),xs.max()
    f=f[y0:y1+1,x0:x1+1]; m=m[y0:y1+1,x0:x1+1]
    h,w=m.shape; s=min(W*fill/w,H*fill/h)
    if hfill: s=H*hfill/h
    nw,nh=int(w*s),int(h*s)
    f=cv2.resize(f,(nw,nh),interpolation=cv2.INTER_CUBIC if s>1 else cv2.INTER_AREA); m=cv2.resize(m,(nw,nh))
    ox,oy=(W-nw)//2,(H-nh)//2
    if ox<0:
        c=-ox; f=f[:,c:c+W]; m=m[:,c:c+W]; nw=W; ox=0
    M=np.zeros((H,W),np.float32); M[oy:oy+nh,ox:ox+nw]=m
    F=np.zeros((H,W,3),np.float32); F[oy:oy+nh,ox:ox+nw]=f
    # shadows: soft wide + contact
    sh1=cv2.GaussianBlur(np.roll(np.roll(M,18,0),14,1),(0,0),16)*0.40
    sh2=cv2.GaussianBlur(np.roll(np.roll(M,4,0),3,1),(0,0),3)*0.30
    sh=np.clip(sh1+sh2,0,0.55)[...,None]
    bg=BG*(1-sh)
    out=F*M[...,None]+bg*(1-M[...,None])
    n=np.random.default_rng(1).normal(0,0.004,out.shape)  # unify grain
    out=np.clip(out+n,0,1)
    cv2.imwrite(f'out/{name}{suffix}.jpg',cv2.cvtColor((out*255).astype(np.uint8),cv2.COLOR_RGB2BGR),[cv2.IMWRITE_JPEG_QUALITY,95])

def label(name):
    img=cv2.cvtColor(cv2.imread(f'in/{name}.jpg'),cv2.COLOR_BGR2RGB)
    f=img.astype(np.float32)/255
    f=tone(f,None)
    f=np.ascontiguousarray(np.rot90(f,1))
    h,w=f.shape[:2]; nw=int(h*3/4); cx=int(w*0.60); x=max(0,min(w-nw,cx-nw//2))
    f=f[:,x:x+nw]; f=cv2.resize(f,(W,H),interpolation=cv2.INTER_CUBIC)
    cv2.imwrite(f'out/{name}.jpg',cv2.cvtColor((f*255).astype(np.uint8),cv2.COLOR_RGB2BGR),[cv2.IMWRITE_JPEG_QUALITY,95])

make('1_face',rot=1,fill=0.97)
make('2_dos',fill=0.97)
make('4_plie',fill=0.97)
make('5_emballe',fill=0.97)
label('3_etiquette')
