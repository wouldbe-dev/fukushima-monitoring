"""Sea-side impermeable wall (steel pipe sheet piles) and the geology along it, read from one TEPCO figure.

Source: handouts_160818_03-j.pdf (18 Aug 2016), page 11: plan, top/bottom lines of the wall and geological section;
page 2 gives the length of the piles as about 21-26 m. Heights in the tables are O.P. metres (T.P. + 1.44 m).
Distances run along the wall from its north-western end. The plan was placed by its northern corner in the detailed
viewer; the bend at x=146 and the corner at x=218 then agree with the GSI coastline within 1 m in x.
"""
import math
# distance, x (south), z (west)
PATH=[(0,-294.6,-7),(75,-294.6,-82),(418,48.3,-89.1),(516,146.1,-86.7),(526,150.5,-95.7),(595,218.3,-96.9),(737,283,28.6),(778,283,68.9)]
END=778
# upper end from this distance on, lower end from this distance on (steps as drawn)
TOP=[(0,4.75),(15,3.76),(561,4.25),(569,7.15),(764,4.75)]
LOW=[(0,-20.16),(7,-20.67),(30,-21.16),(56,-21.66),(146,-21.16),(209,-20.67),(256,-21.16),(292,-21.66),(320,-22.17),(349,-22.66),(425,-22.17),
 (456,-21.66),(481,-21.16),(502,-20.67),(516,-20.36),(547,-19.86),(561,-19.46),(569,-19.27),(583,-18.78),(598,-18.28),(615,-17.78),(631,-17.27),
 (646,-16.78),(664,-16.28),(679,-15.78),(696,-15.28),(717,-14.79),(739,-14.28),(764,-14.18)]
# distance : top of the drawn ground (sea floor before the reclamation), lower face of the medium sandstone,
# upper/lower face of the alternating part, of the fine sandstone, of the coarse sandstone
SOIL=[(0,-0.8,-3.6,-14.4,-18.5,-20.5,-21.2,-23.2,-23.3), (17,-5.9,-6.0,-14.4,-18.8,-21.1,-21.6,-23.8,-23.9), (31,-6.3,-6.3,-14.4,-19.1,-21.5,-22.0,-24.3,-24.4),
 (46,-6.4,-7.9,-14.3,-19.4,-21.9,-22.4,-24.7,-24.8), (60,-7.0,-9.4,-14.3,-19.8,-22.3,-22.7,-25.2,-25.3), (75,-6.9,-10.7,-14.4,-20.0,-22.7,-23.1,-25.6,-25.7),
 (104,-5.4,-10.8,-15.0,-20.0,-23.0,-23.2,-25.8,-25.9), (148,-5.8,-10.8,-16.2,-19.6,-23.2,-23.3,-26.0,-26.1), (177,-4.8,-11.1,-16.6,-19.3,-23.4,-23.7,-26.0,-26.1),
 (206,-4.2,-11.6,-17.0,-19.2,-23.4,-24.5,-26.1,-26.2), (235,-3.9,-12.2,-17.2,-19.1,-23.6,-25.2,-26.1,-26.2), (265,-4.3,-12.6,-17.4,-19.2,-23.9,-25.5,-26.1,-26.2),
 (294,-4.2,-12.7,-17.5,-19.7,-24.1,-25.6,-26.1,-26.2), (323,-3.7,-12.7,-18.0,-20.2,-24.4,-25.4,-26.1,-26.2), (352,-4.2,-12.7,-18.1,-20.6,-24.6,-25.1,-26.0,-26.1),
 (381,-4.3,-12.4,-18.1,-20.9,-24.7,-24.8,-26.0,-26.1), (410,-4.3,-12.0,-17.5,-20.9,-24.4,-24.5,-25.8,-25.9), (440,-3.7,-11.4,-16.7,-20.5,-23.7,-23.8,-25.6,-25.7),
 (469,-3.9,-10.9,-15.6,-19.9,-23.0,-23.2,-25.2,-25.3), (498,-3.8,-10.3,-14.6,-19.2,-22.2,-22.5,-24.7,-24.8), (512,-3.6,-10.1,-14.0,-18.9,-21.8,-22.3,-24.9,-25.0),
 (542,-3.6,-10.0,-13.5,-18.5,-21.5,-22.1,-24.6,-24.7), (571,-3.5,-9.6,-12.5,-17.6,-20.7,-21.4,-24.3,-24.4), (585,-3.6,-9.3,-12.0,-17.2,-20.3,-21.1,-24.1,-24.2),
 (615,-4.2,-8.5,-11.0,-16.2,-19.4,-20.3,-23.4,-23.7), (644,-4.7,-7.5,-10.0,-15.3,-18.5,-19.6,-22.3,-22.6), (673,-2.1,-6.6,-9.1,-14.4,-17.5,-18.8,-21.2,-21.5),
 (702,-0.9,-5.5,-8.1,-13.6,-16.7,-17.6,-20.2,-20.6), (731,0.4,-4.3,-7.2,-12.9,-16.0,-16.4,-19.5,-20.0), (760,1.3,-3.4,-6.5,-12.5,-15.5,-15.7,-19.3,-19.9),
 (790,1.7,-2.6,-6.0,-12.1,-15.2,-15.7,-19.2,-19.8)]
FLOOR=-30
def step(table,s):return [v for a,v in table if a<=s][-1]
def line(table,s):
    for p,q in zip(table,table[1:]):
        if p[0]<=s<=q[0]:return [a+(b-a)*(s-p[0])/(q[0]-p[0]) for a,b in zip(p[1:],q[1:])]
    raise ValueError(s)
def pieces():
    """straight pieces between bends and height steps: s0, s1, top, bottom"""
    cut=sorted({a for t in (TOP,LOW,PATH) for a,*_ in t if a<=END})
    return [(a,b,step(TOP,a),step(LOW,a)) for a,b in zip(cut,cut[1:])]
def parts():
    """boxes for the 3D models: x, z, length, width, low, high, rotation, kind, colour, opacity (O.P.)"""
    out=[]
    for a,b,top,low in pieces():
        (x,z),(u,v)=line(PATH,a),line(PATH,b);bar=[(x+u)/2,(z+v)/2,math.hypot(u-x,v-z)];rot=math.atan2(z-v,u-x)
        for w,lo,hi,color,alpha in ((1.25,low,top,'#44c8f7',.22),(1.6,top-.45,top,'#44c8f7',.9),(1.6,low,low+.45,'#44c8f7',.95)):
            out.append([round(q,3) for q in (*bar,w,lo,hi,rot)]+['box',color,alpha])
    return out
def data():
    """geological section along the wall in the format of geology.section(), T.P."""
    lengths=[t-l for a,_,t,l in pieces() if a<764];assert 21<=min(lengths)<22 and 26<max(lengths)<27   # published: about 21-26 m; the last 14 m are drawn shorter
    assert abs(sum(math.dist(p[1:],q[1:]) for p,q in zip(PATH,PATH[1:]))-END)<6                      # published: about 780 m
    pts=[];tops=[]
    for s in sorted({*range(0,END+1,12),*(a for a,*_ in PATH)}):
        x,z=line(PATH,s);top,*v=line(SOIL,s);low=step(LOW,s)
        assert all(a>=b for a,b in zip([top,*v],v)),s
        assert v[2]>low>v[3],s                                    # ends between the alternating part and the fine sandstone
        pts.append([round(x,1),round(z,1),None,*[round(q-1.44,2) for q in v],None]);tops.append(round(top-1.44,2))
    return {'low':FLOOR-1.44,'pts':pts,'top':tops}
