"""Two geological sections for the wide 3D view, read from a TEPCO figure at build time.

Source: TEPCO 170626j0301.pdf, page 63 (fig. 4, section A-A', west-east) and page 64 (fig. 5, B-B', north-south).
Heights in the tables are O.P. metres as printed; section() converts them to T.P. (O.P. - 1.44 m).
Scene metres: +x south, +z west. The section lines were fitted to today's terrain (mean height error about 3 m).
Lenses, fill and pre-excavation ground are omitted; the top of the drawing follows the terrain of the 3D view.
"""
import seawall
N=None
KEYS=('terrace','sand','alt0','alt1','fine0','fine1','coarse0','coarse1','t2')
# distance from the west end of A-A' : lower face of the terrace deposit, lower face of the medium sandstone,
# upper/lower face of the alternating part, of the fine sandstone, of the coarse sandstone, upper face of T2
A=[(306,34.8,N,34.2,30.8,25.0,24.4,21.7,21.0,-8.0),(383,34.0,N,33.1,28.1,22.7,22.3,19.6,18.9,-10.3),(459,32.9,N,32.2,25.7,21.0,20.7,17.5,16.8,-12.4),(612,31.8,N,31.1,20.2,16.0,15.4,12.7,12.0,-17.2),
 (689,31.8,31.3,28.2,17.7,13.3,13.0,10.4,9.7,-19.5),(842,30.6,29.2,22.8,12.2,8.7,7.7,5.6,4.9,-24.6),(918,29.4,28.7,19.8,10.2,5.9,4.9,3.0,2.3,-27.1),(995,28.1,27.1,16.8,7.5,3.4,2.4,0.6,0,-29.2),
 (1071,27.6,24.6,13.4,5.1,1.1,0.3,-2.0,-2.6,-31.3),(1148,27.2,21.3,9.7,3.1,-1.1,-2.2,-4.5,-5.1,-33.4),(1224,27.1,15.4,7.0,0.5,-3.8,-4.7,-7.0,-7.5,-35.2),(1301,26.5,12.4,3.9,-2.7,-6.4,-7.5,-9.4,-9.9,-37.1),
 (1377,N,8.2,0.7,-5.2,-8.6,-9.8,-11.7,-12.2,-39.1),(1454,N,3.6,-2.0,-7.5,-10.8,-12.8,-14.0,-14.5,-41.0),(1530,N,0,-5.7,-10.6,-13.7,-15.2,-16.4,-16.9,-42.9),(1607,N,-2.4,-8.3,-13.2,-16.7,-17.5,-18.8,-19.2,-44.9),
 (1683,N,-4.9,-10.6,-15.8,-19.7,-20.5,-21.4,-21.8,-46.8),(1760,N,-9.4,-15.2,-18.5,-22.5,-23.1,-23.9,-24.3,-48.8),(1836,N,-13.3,-19.1,-21.2,-25.2,-25.7,-26.4,-26.7,-50.7),(1913,N,-16.1,-21.7,-23.6,-27.8,-28.3,-28.8,-29.1,-52.6)]
B=[(90,25.3,3.5,-5.3,-8.5,-14.5,-14.9,-15.6,-15.9),(181,23.6,3.7,-3.5,-8.2,-14.0,-14.4,-15.3,-15.6),(271,21.8,3.9,-3.1,-8.2,-13.4,-13.8,-14.9,-15.2),(361,N,3.7,-3.9,-8.2,-13.0,-13.4,-14.6,-14.9),
 (452,20.2,3.1,-4.0,-8.2,-12.8,-13.3,-14.6,-15.0),(542,20.4,3.9,-2.6,-9.0,-12.7,-13.2,-14.8,-15.3),(632,18.8,4.6,-1.9,-9.1,-12.6,-13.1,-15.0,-15.4),(723,8.3,3.9,-3.3,-9.3,-12.5,-13.0,-15.5,-15.8),
 (813,6.7,2.6,-4.4,-9.3,-12.5,-13.0,-16.0,-16.3),(904,N,1.9,-5.8,-9.4,-13.1,-13.7,-16.4,-16.7),(994,N,1.7,-5.8,-9.4,-13.8,-14.3,-16.9,-17.3),(1084,N,2.6,-5.7,-9.4,-13.8,-14.3,-17.4,-17.8),
 (1175,22.9,1.5,-6.6,-10.3,-13.6,-14.1,-17.7,-18.0),(1265,23.3,1.5,-6.6,-10.5,-13.8,-14.3,-17.9,-18.3),(1355,23.6,.8,-6.6,-11.4,-14.5,-14.8,-18.1,-18.5),(1446,N,.4,-7.6,-12.3,-15.6,-16.0,-18.5,-18.9),
 (1536,N,-.6,-9.1,-13.5,-16.8,-17.2,-19.0,-19.4),(1626,N,-2.6,-10.2,-14.8,-17.2,-17.8,-19.4,-19.8),(1717,N,-3.5,-10.2,-14.8,-17.5,-18.3,-19.9,-20.3),(1807,N,-3.3,-10.2,-14.7,-17.9,-19.0,-20.3,-20.8),
 (1897,N,-3.9,-9.1,-14.1,-18.1,-18.4,-20.3,-20.8),(1988,N,-3.5,-8.2,-12.8,-17.0,-17.9,-19.9,-20.5),(2078,N,-2.1,-7.3,-11.4,-16.1,-16.8,-19.5,-20.1),(2168,N,-2.4,-6.8,-11.6,-15.5,-16.2,-19.0,-19.5),
 (2259,N,-1.2,-5.7,-10.7,-14.7,-15.3,-18.4,-18.8),(2349,N,.4,-4.6,-9.4,-13.8,-14.3,-17.5,-17.9),(2439,N,1.5,-3.1,-8.2,-12.3,-13.2,-16.2,-16.6),(2530,N,3.1,-2.4,-7.4,-10.9,-11.4,-14.7,-15.1),(2620,N,4.9,0,-5.8,-9.0,-9.6,-13.0,-13.4)]
AX,AZ,BX,BZ=-20,1745,-1860,100    # A-A': x=-20, z=1745-s; B-B': x=-1860+s, z=100
# borings of 2022 for the discharge outlet (Fukushima Prefecture 507571.pdf): sea floor and end of hole, T.P.
OFFSHORE=[('約1,000 m沖',-11.86,-23.10),('約700 m沖',-11.07,-32.35),('約400 m沖',-8.80,-31.10)]
def at(table,s,k,near=100):
    """linear interpolation of column k; None where neither neighbour within `near` metres has a value"""
    for p,q in zip(table,table[1:]):
        if p[0]<=s<=q[0]:
            a,b=p[k],q[k]
            if a is None or b is None:
                a,b=(b,b) if a is None else (a,a)
                if a is None or abs(s-(q if p[k] is None else p)[0])>near/2:return None
            return a+(b-a)*(s-p[0])/(q[0]-p[0])
    raise ValueError(s)
def section(table,place,step,low,cols):
    out=[];s,end=table[0][0],table[-1][0]
    while s<=end:
        x,z=place(s);v=[at(table,s,k) if k<cols else None for k in range(1,10)]
        out.append([x,z,*[None if q is None else round(q-1.44,2) for q in v]]);s+=step
    return {'low':low,'pts':out}
def data():
    out={'sea':seawall.data(),'a':section(A,lambda s:(AX,AZ-s),12,-60,10),'b':section(B,lambda s:(BX+s,BZ),12,-31.4,9),'offshore':OFFSHORE}
    # lower face of the medium sandstone around Units 1-4, extended from the two sections
    base=at(B,AX-BX,2);x0,z0,d,n,m=-340,-10,20,35,24
    out['base']={'x0':x0,'z0':z0,'d':d,'n':n,'m':m,'y':[round(at(A,AZ-(z0+j*d),2)+at(B,x0+i*d-BX,2)-base-1.44,2) for j in range(m) for i in range(n)]}
    for k in ('a','b','sea'):
        for p in out[k]['pts']:
            v=[q for q in p[2:] if q is not None];assert all(a>=b for a,b in zip(v,v[1:])),(k,p)
    # the section along the sea-side wall must agree with A-A' where the wall crosses it
    s=next(q for q in range(seawall.END) if seawall.line(seawall.PATH,q)[0]>=AX and q>75);v=seawall.line(seawall.SOIL,s)
    for k in range(1,8):assert abs(v[k]-at(A,AZ-seawall.line(seawall.PATH,s)[1],k+1))<1.5,(k,v[k],at(A,AZ-seawall.line(seawall.PATH,s)[1],k+1))
    # both sections must agree where they cross
    for k in range(2,9):assert abs(at(A,AZ-BZ,k)-at(B,AX-BX,k))<2.5,(k,at(A,AZ-BZ,k),at(B,AX-BX,k))
    return out
