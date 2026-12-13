"""Dimensionless, uncalibrated flow scenarios. Coordinates are model metres."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from scipy.ndimage import map_coordinates

step = 5
x, z, d = np.mgrid[-275:146:5, -87.5:88:5, 2.5:20:5]
origin = np.array([a.flat[0] for a in (x,z,d)])
shape = x.shape
ids = np.arange(x.size).reshape(shape)

def solve(tilt, drain, recharge=0., deep=0., walls=(), ice=.05, sea=0., sd=.04, delta=None):
    conductance=[]
    # Finite-volume balance on cubic cells. Omitted faces have zero flux.
    rows, cols, weights = [], [], []
    for axis in range(3):
        left = [slice(None)]*3
        right = left.copy()
        left[axis],right[axis] = slice(None,-1),slice(1,None)
        a,b = ids[tuple(left)].ravel(),ids[tuple(right)].ravel()
        g = np.full(len(a), .12 if axis==2 else 1.)
        if axis==1:
            g[z.ravel()[a]==27.5] *= ice
        if axis<2 and walls:
            u,v=[grid.ravel()[a] for grid in ((x,z) if axis==0 else (z,x))]
            hit=np.zeros_like(u,dtype=bool)
            for line in walls:
                for p,q in zip(line,line[1:]):
                    dv=q[1-axis]-p[1-axis]
                    if dv==0:continue
                    t=(v-p[1-axis])/dv
                    cross=p[axis]+t*(q[axis]-p[axis])
                    hit|=(t>=0)&(t<1)&(cross>=u)&(cross<u+step)
            g[hit&(d.ravel()[a]<10)]*=.1
        conductance.append(g.reshape(ids[tuple(left)].shape))
        rows.extend([a,b,a,b])
        cols.extend([a,b,b,a])
        weights.extend([g,g,-g,-g])
    # Fixed inland head through half a cell. Drainage is distributed,
    # without assigning a pumping rate to any individual monitoring well.
    inland = 2.*(z==87.5)
    sink = drain*((z==-82.5)&(d==2.5))+sd*((z==57.5)&(d==2.5))
    ocean = sea*(z==-87.5)
    # Downward recharge enters at the top. The optional lower exchange
    # boundary connects to a reservoir with relative head zero.
    supply = recharge*((d==2.5)&(z<25)&(z>-55))
    exchange = deep*(d==17.5)
    rows.append(ids.ravel());cols.append(ids.ravel());weights.append((inland+sink+exchange+ocean).ravel())
    matrix = coo_matrix((np.concatenate(weights),(np.concatenate(rows),np.concatenate(cols))),
                        shape=(x.size,x.size)).tocsr()
    # With paired regional heads, take GD as zero datum, and constrain
    # the inland boundary and SD exchange to the SD-GD difference.
    boundary=1+tilt*(x+65)/210 if delta is None else np.full_like(x,float(delta),dtype=float)
    imposed=inland*boundary
    if delta is not None:imposed+=sink*(z==57.5)*delta
    rhs=(imposed+supply).ravel()
    h = spsolve(matrix,rhs)
    assert np.max(np.abs(matrix@h-rhs))<1e-9
    h=h.reshape(shape)
    balance=imposed-inland*h+supply-(sink+exchange+ocean)*h
    assert abs(balance.sum())<1e-8
    velocity=[]
    for axis in range(3):
        flux = -np.diff(h,axis=axis)*conductance[axis]
        edges=list(shape);edges[axis]+=1
        face=np.zeros(edges)
        sl=[slice(None)]*3;sl[axis]=slice(1,-1)
        face[tuple(sl)]=flux
        if axis==1:face[:,0,:]=-sea*h[:,0,:]
        if axis==1:face[:,-1,:]=2*(h[:,-1,:]-boundary[:,-1,:])
        if axis==2:
            face[:,:,0]=supply[:,:,0]+(imposed-inland*boundary)[:,:,0]-sink[:,:,0]*h[:,:,0]
            face[:,:,-1]=exchange[:,:,-1]*h[:,:,-1]
        velocity.append((np.take(face,range(shape[axis]),axis=axis)+
                         np.take(face,range(1,shape[axis]+1),axis=axis))/2)
    return velocity

sampled={'No.0-3-2','No.1','No.1-6','No.2-6','No.3-3'}
def depths(label,depth):
    return [depth,depth*.75,depth*.5,depth-int(label in sampled)]
