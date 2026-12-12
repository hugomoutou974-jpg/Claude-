import cv2, numpy as np
W,H=1200,1600
def noise(r,sc,sig):
    n=cv2.resize(r.normal(0,1,(max(2,H//sc),max(2,W//sc))).astype(np.float32),(W,H),interpolation=cv2.INTER_CUBIC)
    return cv2.GaussianBlur(n,(0,0),sig) if sig else n
def crack(r,img,x,y,ang,length):
    pts=[(x,y)]
    for _ in range(length):
        ang+=r.normal(0,0.35); x+=6*np.cos(ang); y+=6*np.sin(ang); pts.append((x,y))
    p=np.array(pts,np.int32)
    cv2.polylines(img,[p],False,1.0,1,cv2.LINE_AA)
    if r.random()<0.6:
        i=r.integers(len(pts)//3,len(pts)); bx,by=pts[i]
        crack(r,img,bx,by,ang+r.choice([-1,1])*0.9,length//3)
def concrete(seed=11):
    r=np.random.default_rng(seed)
    L=np.full((H,W),0.66,np.float32)
    L+=0.016*noise(r,200,40)+0.014*noise(r,60,12)+0.014*noise(r,15,3)+0.012*noise(r,4,0.8)
    # darker patches / stains
    st=noise(r,120,25); L-=0.035*np.clip(st-0.8,0,None)
    # pores and specks
    sp=r.random((H,W)); L-=0.10*(sp>0.9985).astype(np.float32)*cv2.GaussianBlur(r.random((H,W)).astype(np.float32),(0,0),0.6)
    L+=cv2.GaussianBlur(r.normal(0,1,(H,W)).astype(np.float32),(0,0),0.6)*0.028
    sp2=np.zeros((H,W),np.float32)
    for _ in range(40):
        cv2.circle(sp2,(int(r.integers(0,W)),int(r.integers(0,H))),int(r.integers(1,3)),1,-1,cv2.LINE_AA)
    L-=0.12*cv2.GaussianBlur(sp2,(0,0),0.8)
    # hairline cracks
    c=np.zeros((H,W),np.float32)
    for x,y,a,l in [(-10,300,0.35,160),(1210,1100,3.4,140),(300,1610,-1.2,120),(900,-10,1.9,90)]:
        crack(r,c,x,y,a,l)
    c=cv2.GaussianBlur(c,(0,0),0.7); L-=0.16*c; L+=0.04*np.roll(np.roll(c,1,0),1,1)
    yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
    v=((xx-W/2)/W)**2+((yy-H/2)/H)**2
    L+=0.03*(1-(xx/W*0.5+yy/H*0.5))-0.10*v
    return np.clip(np.stack([L*0.995,L*1.0,L*1.005],-1),0,1)
