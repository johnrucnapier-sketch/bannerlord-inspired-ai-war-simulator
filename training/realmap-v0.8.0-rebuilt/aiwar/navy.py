"""Naval geography and movement for realmap.

Water faces in the bundled navmesh are not walkable and have empty neighbor
lists. This module rebuilds a sea mesh from shared edges, derives ports from
land access to large water bodies, and adds embark/sail/landing, sea supply
and blockade. Land pathfinding is unchanged: ordinary move/dispatch still use
land routes unless a naval command or a sea-only supply hop is used.
"""
from __future__ import annotations
import math
import heapq
from collections import defaultdict
from functools import lru_cache

# Only the two large water bodies are navigable: the ocean and the eastern sea.
# Smaller lake components would otherwise mark inland towns as ports.
MIN_SEA_FACES = 100
# Maximum land-path distance from a settlement gate to a navigable shore.
PORT_ACCESS = 36000
# Hostile embarked unit within this distance of a harbor blockades the port.
BLOCKADE_RADIUS = 5000
# Default embarked speed: twice a realmap party (1000).
DEFAULT_SHIP_SPEED = 2000
CONTACT = 500

def enabled(w):
    return bool(w.cfg.get('mode')=='realmap' and w.cfg.get('navy_enabled'))

def at_sea(u):
    return bool(u.get('embarked'))

def ship_speed(w):
    return int(w.cfg.get('speeds',{}).get('ship', DEFAULT_SHIP_SPEED))

def _load_raw():
    from .real_map import ROOT
    import json
    return json.loads((ROOT/'navigation.json').read_text(encoding='utf-8'))

class SeaMesh:
    def __init__(self):
        from .real_map import contains, local_path, segment_parameters
        self.contains=contains
        self.local_path=local_path
        self.segment_parameters=segment_parameters
        data=_load_raw()
        self.vertices=[(round(x*1000),round(y*1000)) for x,y in data['vertices_xy']]
        water=[f for f in data['faces'] if f['category']=='water']
        self.all_water={f['id']:f for f in water}
        edge_faces=defaultdict(list)
        for f in data['faces']:
            vs=f['vertices']
            for a,b in zip(vs,vs[1:]+vs[:1]):
                edge_faces[tuple(sorted((a,b)))].append(f)
        w_adj=defaultdict(set)
        for e,fs in edge_faces.items():
            waters=[f['id'] for f in fs if f['category']=='water']
            for i,a in enumerate(waters):
                for b in waters[i+1:]:
                    w_adj[a].add(b);w_adj[b].add(a)
        comp={};cid=0;seen=set()
        sizes={}
        for i in sorted(self.all_water):
            if i in seen:continue
            stack=[i];seen.add(i);cur=[i]
            while stack:
                k=stack.pop()
                for j in w_adj[k]:
                    if j not in seen:
                        seen.add(j);stack.append(j);cur.append(j)
            for x in cur:comp[x]=cid
            sizes[cid]=len(cur);cid+=1
        order=sorted(sizes,key=lambda k:-sizes[k])
        remap={old:new for new,old in enumerate(order)}
        self.component={i:remap[c] for i,c in comp.items()}
        self.component_size={remap[c]:n for c,n in sizes.items()}
        self.navigable={c for c,n in self.component_size.items() if n>=MIN_SEA_FACES}
        self.faces={i:dict(self.all_water[i],neighbors=sorted(w_adj[i])) for i in self.all_water if self.component[i] in self.navigable}
        self.polys={i:[self.vertices[v] for v in f['vertices']] for i,f in self.faces.items()}
        self.centers={i:(round(sum(p[0] for p in ps)/len(ps)),round(sum(p[1] for p in ps)/len(ps))) for i,ps in self.polys.items()}
        self.bins=defaultdict(list)
        for i,ps in self.polys.items():
            for x in range(min(p[0] for p in ps)//10000,max(p[0] for p in ps)//10000+1):
                for y in range(min(p[1] for p in ps)//10000,max(p[1] for p in ps)//10000+1):
                    self.bins[x,y].append(i)
        self.portals={}
        for i,f in self.faces.items():
            for j in f['neighbors']:
                if j not in self.faces:continue
                shared=set(f['vertices'])&set(self.faces[j]['vertices'])
                if len(shared)!=2:continue
                a,b=[self.vertices[k] for k in sorted(shared)]
                self.portals[i,j]=((a[0]+b[0])//2,(a[1]+b[1])//2)
        # Land-water quays for navigable seas. Land faces come from the land mesh later.
        self._edge_faces=edge_faces
        self._raw_faces=data['faces']
        self.coast_by_land=defaultdict(list)

    def bind_land(self):
        if self.coast_by_land:return
        from .real_map import mesh
        land=mesh()
        for e,fs in self._edge_faces.items():
            waters=[f for f in fs if f['category']=='water' and self.component.get(f['id']) in self.navigable]
            lands=[f for f in fs if f['id'] in land.faces]
            if not waters or not lands:continue
            a,b=e
            mx=(self.vertices[a][0]+self.vertices[b][0])//2
            my=(self.vertices[a][1]+self.vertices[b][1])//2
            for wf in waters:
                cid=self.component[wf['id']]
                cx,cy=self.centers[wf['id']]
                harbor=((mx*2+cx)//3,(my*2+cy)//3)
                if self.face(*harbor) is None:
                    harbor=(cx,cy)
                for lf in lands:
                    lx,ly=land.centers[lf['id']]
                    quay=((mx*2+lx)//3,(my*2+ly)//3)
                    if land.face(*quay) is None:
                        quay=(lx,ly)
                    self.coast_by_land[lf['id']].append(dict(land_face=lf['id'],water_face=wf['id'],component=cid,quay=quay,harbor=harbor))

    @lru_cache(maxsize=32768)
    def face(self,x,y):
        for i in self.bins.get((x//10000,y//10000),[]):
            if self.contains(self.polys[i],x,y):return i
        return None

    @lru_cache(maxsize=8192)
    def face_route(self,start,goal):
        if start==goal:return (start,)
        if start not in self.faces or goal not in self.faces:return None
        if self.component[start]!=self.component[goal]:return None
        costs={start:0};parents={};heap=[(0,start)]
        target=self.centers[goal]
        while heap:
            _,i=heapq.heappop(heap)
            if i==goal:
                out=[i]
                while i!=start:i=parents[i];out.append(i)
                return tuple(reversed(out))
            for j in self.faces[i]['neighbors']:
                if j not in self.faces or (i,j) not in self.portals:continue
                step=math.dist(self.centers[i],self.portals[i,j])+math.dist(self.portals[i,j],self.centers[j])
                cost=costs[i]+step
                if cost<costs.get(j,math.inf):
                    costs[j]=cost;parents[j]=i
                    heapq.heappush(heap,(cost+math.dist(self.centers[j],target),j))
        return None

    def route(self,start_xy,end_xy):
        start=self.face(*start_xy);goal=self.face(*end_xy)
        if start is None or goal is None:return None
        ids=self.face_route(start,goal)
        if ids is None:return None
        out=[];at=start_xy
        for i,j in zip(ids,ids[1:]):
            target=self.portals[i,j]
            part=self.local_path(self.polys[i],at,target)
            if part is None:return None
            out.extend(part);at=target
        part=self.local_path(self.polys[ids[-1]],at,end_xy)
        return out+part if part is not None else None

    def clear_segment(self,a,b):
        start=(a['x'],a['y']);end=(b['x'],b['y'])
        ids=set()
        for x in range(min(start[0],end[0])//10000,max(start[0],end[0])//10000+1):
            for y in range(min(start[1],end[1])//10000,max(start[1],end[1])//10000+1):
                ids.update(self.bins.get((x,y),[]))
        ts=sorted(set(t for i in ids for t in self.segment_parameters(self.polys[i],start,end)))
        return all(any(self.contains(self.polys[i],start[0]+(end[0]-start[0])*(l+r)/2,start[1]+(end[1]-start[1])*(l+r)/2) for i in ids) for l,r in zip(ts,ts[1:]))

@lru_cache(maxsize=1)
def sea_mesh():
    return SeaMesh()

def _nearest_land_face(x,y):
    from .real_map import mesh
    m=mesh()
    hit=m.face(x,y)
    if hit is not None:return hit
    best=None
    for dx in range(-3,4):
        for dy in range(-3,4):
            for i in m.bins.get((x//10000+dx,y//10000+dy),[]):
                cx,cy=m.centers[i];d=math.hypot(cx-x,cy-y)
                if best is None or d<best[0]:best=(d,i)
    return None if best is None else best[1]

def _land_shore_access(x,y,max_dist=PORT_ACCESS):
    """Return the closest navigable quay/harbor reachable by land within max_dist."""
    from .real_map import mesh
    m=mesh();sea=sea_mesh();sea.bind_land()
    start=_nearest_land_face(x,y)
    if start is None:return None
    costs={start:0};parents={};heap=[(0,start)];best=None
    while heap:
        d,i=heapq.heappop(heap)
        if d>max_dist or d!=costs[i]:continue
        for coast in sea.coast_by_land.get(i,()):
            extra=math.dist(m.centers[i],coast['quay'])
            total=d+extra
            if total<=max_dist and (best is None or total<best[0]):
                best=(total,coast)
        for j in m.faces[i]['neighbors']:
            if j not in m.faces:continue
            step=math.dist(m.centers[i],m.portals[i,j])+math.dist(m.portals[i,j],m.centers[j]) if (i,j) in m.portals else math.dist(m.centers[i],m.centers[j])
            nd=d+step
            if nd<costs.get(j,math.inf) and nd<=max_dist:
                costs[j]=nd;parents[j]=i;heapq.heappush(heap,(nd,j))
    return None if best is None else best[1]

def discover_site(x,y,max_dist=PORT_ACCESS):
    access=_land_shore_access(x,y,max_dist)
    if not access:return None
    return dict(is_port=True,sea_component=access['component'],
                harbor_x=access['harbor'][0],harbor_y=access['harbor'][1],
                quay_x=access['quay'][0],quay_y=access['quay'][1],
                water_face=access['water_face'])

def attach(w):
    """Derive ports/coastal villages and public navy map facts. Called from real_map.initialize."""
    if not w.cfg.get('navy_enabled',False):return
    sea_mesh().bind_land()
    w.cfg.setdefault('navy_rules','v1')
    w.cfg.setdefault('port_access',PORT_ACCESS)
    w.cfg.setdefault('blockade_radius',BLOCKADE_RADIUS)
    speeds=w.cfg.setdefault('speeds',{})
    speeds.setdefault('ship',DEFAULT_SHIP_SPEED)
    ports=[]
    for c in w.cities.values():
        site=discover_site(c['x'],c['y'],w.cfg['port_access'])
        if site:
            c.update(site)
            ports.append(c['id'])
        else:
            c.update(is_port=False,sea_component=None,harbor_x=None,harbor_y=None,quay_x=None,quay_y=None)
        c['blockaded']=False
    coasts=[]
    for v in w.villages.values():
        site=discover_site(v['x'],v['y'],w.cfg['port_access'])
        if site:
            v.update(is_coastal=True,sea_component=site['sea_component'],
                     harbor_x=site['harbor_x'],harbor_y=site['harbor_y'],
                     quay_x=site['quay_x'],quay_y=site['quay_y'])
            coasts.append(v['id'])
        else:
            v.update(is_coastal=False,sea_component=None,harbor_x=None,harbor_y=None,quay_x=None,quay_y=None)
    if hasattr(w,'map_info') and isinstance(w.map_info,dict):
        w.map_info['navy']=dict(rules=w.cfg['navy_rules'],navigable_components=sorted(sea_mesh().navigable),
                                port_access=w.cfg['port_access'],blockade_radius=w.cfg['blockade_radius'],
                                ship_speed=speeds['ship'],ports=sorted(ports),coastal_villages=sorted(coasts))

def is_port(site):
    return bool(site and site.get('is_port') or site and site.get('is_coastal'))

def port_city(w,cid):
    c=w.cities.get(cid)
    return c if c and c.get('is_port') else None

def landing_site(w,sid):
    if sid in w.cities and w.cities[sid].get('is_port'):return w.cities[sid]
    if sid in w.villages and w.villages[sid].get('is_coastal'):return w.villages[sid]
    return None

def harbor_of(site):
    return (site['harbor_x'],site['harbor_y']) if site and site.get('harbor_x') is not None else None

def quay_of(site):
    return (site['quay_x'],site['quay_y']) if site and site.get('quay_x') is not None else None

def _append(path,part):
    if not part:return path
    if path and part and path[-1]==part[0]:part=part[1:]
    path.extend(part);return path

def _standin(x,y):
    return dict(id='tmp',x=x,y=y)

def _land_to(src_x,src_y,dst_x,dst_y):
    from .navigation import find_route
    if (src_x,src_y)==(dst_x,dst_y):return []
    return find_route({'kind':'navmesh'},_standin(src_x,src_y),dst_x,dst_y)

def _walk_to_quay(u,port):
    # Close enough to the quay or harbor: step straight in. Recomputed
    # land routes near the waterline otherwise oscillate on backwards waypoints.
    if port.get('harbor_x') is not None and math.hypot(u['x']-port['harbor_x'],u['y']-port['harbor_y'])<=2500:
        if math.hypot(u['x']-port['quay_x'],u['y']-port['quay_y'])<=2500:
            return [] if (u['x'],u['y'])==(port['quay_x'],port['quay_y']) else [[port['quay_x'],port['quay_y']]]
        return [[port['harbor_x'],port['harbor_y']]]
    if math.hypot(u['x']-port['quay_x'],u['y']-port['quay_y'])<=2500:
        return [] if (u['x'],u['y'])==(port['quay_x'],port['quay_y']) else [[port['quay_x'],port['quay_y']]]
    land=_land_to(u['x'],u['y'],port['quay_x'],port['quay_y'])
    if land is not None:return land
    if _unit_near_port(u,port,radius=2000):
        land=_land_to(port['x'],port['y'],port['quay_x'],port['quay_y'])
        if land is not None:return land
        return [[port['quay_x'],port['quay_y']]]
    return None

def transit_path(w,u,dest_x,dest_y,embark=None,dest=None):
    """Land to embark + sea crossing + land to destination. dest/embark are optional sites."""
    sea=sea_mesh()
    start=(u['x'],u['y'])
    if dest is None:
        dest=_nearest_site(w,dest_x,dest_y,same_as=embark)
    path=[]
    if at_sea(u) or sea.face(*start) is not None:
        if dest is None:
            return sea.route(start,(dest_x,dest_y))
        sea_part=sea.route(start,harbor_of(dest))
        if sea_part is None:return None
        _append(path,sea_part)
        _append(path,[list(quay_of(dest))])
        if (dest_x,dest_y)!=quay_of(dest):
            land=_land_to(dest['quay_x'],dest['quay_y'],dest_x,dest_y)
            if land is None:return None
            _append(path,land)
        return path or None
    if embark is None:
        embark=_embark_port(w,u,dest)
    if embark is None:return None
    land=_walk_to_quay(u,embark)
    if land is None:return None
    _append(path,land)
    _append(path,[list(harbor_of(embark))])
    if dest is None:
        sea_part=sea.route(harbor_of(embark),(dest_x,dest_y))
        if sea_part is None:return None
        return _append(path,sea_part)
    if embark.get('sea_component')!=dest.get('sea_component'):return None
    sea_part=sea.route(harbor_of(embark),harbor_of(dest))
    if sea_part is None:return None
    _append(path,sea_part)
    _append(path,[list(quay_of(dest))])
    if (dest_x,dest_y)!=quay_of(dest):
        land=_land_to(dest['quay_x'],dest['quay_y'],dest_x,dest_y)
        if land is None:return None
        _append(path,land)
    return path or None

def _nearest_site(w,x,y,same_as=None):
    best=None
    sites=list(w.cities.values())+list(w.villages.values())
    for s in sites:
        if not (s.get('is_port') or s.get('is_coastal')):continue
        if same_as and s.get('sea_component')!=same_as.get('sea_component'):continue
        d=math.hypot(s['x']-x,s['y']-y)
        # Prefer the site whose gate or harbor is this destination.
        if (s['x'],s['y'])==(x,y) or harbor_of(s)==(x,y) or quay_of(s)==(x,y):
            return s
        if best is None or d<best[0]:best=(d,s)
    if best and best[0]<=w.cfg.get('port_access',PORT_ACCESS):
        return best[1]
    return None

def _unit_near_port(u,c,radius=2000):
    if not c:return False
    if math.hypot(u['x']-c['x'],u['y']-c['y'])<=radius:return True
    if c.get('quay_x') is not None and math.hypot(u['x']-c['quay_x'],u['y']-c['quay_y'])<=radius:return True
    if c.get('harbor_x') is not None and math.hypot(u['x']-c['harbor_x'],u['y']-c['harbor_y'])<=radius:return True
    return False

def _friendly_ports(w,nation,component=None):
    out=[]
    for c in w.cities.values():
        if c['nation']==nation and c.get('is_port') and not w.besieged(c['id']):
            if component is None or c.get('sea_component')==component:
                out.append(c)
    return out

def _embark_port(w,u,dest=None):
    component=dest.get('sea_component') if dest else None
    choices=_friendly_ports(w,u['nation'],component)
    # Prefer a port the unit is already at, otherwise the nearest reachable one.
    here=[c for c in choices if _unit_near_port(u,c)]
    if here:
        return min(here,key=lambda c:(math.hypot(u['x']-c['x'],u['y']-c['y']),c['id']))
    best=None
    for c in choices:
        if blockaded(w,c) and dest is not c:  # still allow leaving? blocked port cannot embark
            continue
        land=_land_to(u['x'],u['y'],c['x'],c['y'])
        if land is None:continue
        length=0;last=(u['x'],u['y'])
        for q in land:
            length+=math.dist(last,q);last=tuple(q)
        if best is None or length<best[0]:best=(length,c)
    return None if best is None else best[1]

def blockaded(w,site):
    if not site or not (site.get('is_port') or site.get('is_coastal')):return False
    harbor=harbor_of(site)
    if not harbor:return False
    radius=w.cfg.get('blockade_radius',BLOCKADE_RADIUS)
    for u in w.units.values():
        if not u.get('embarked') or u['battle'] or not u.get('healthy'):continue
        if not w.hostile(site['nation'],u['nation']):continue
        if math.hypot(u['x']-harbor[0],u['y']-harbor[1])<=radius:
            return True
    return False

def refresh(w):
    if not enabled(w):return
    for c in w.cities.values():
        if c.get('is_port'):c['blockaded']=blockaded(w,c)

def update_embarked(w,u):
    if not enabled(w):return
    sea=sea_mesh()
    u['embarked']=sea.face(u['x'],u['y']) is not None

def in_harbor_zone(w,u,site):
    harbor=harbor_of(site)
    if not harbor:return False
    return math.hypot(u['x']-harbor[0],u['y']-harbor[1])<=w.cfg.get('blockade_radius',BLOCKADE_RADIUS)

def can_sea_siege(w,nation,cid,unit=None):
    c=port_city(w,cid)
    if not c or not w.hostile(nation,c['nation']):return False
    units=[unit] if unit is not None else [u for u in w.units.values() if u['nation']==nation and u['kind']=='party' and u.get('healthy')]
    for u in units:
        if not u or u['nation']!=nation or not u.get('healthy'):continue
        if in_harbor_zone(w,u,c) or _unit_near_port(u,c,radius=1500):
            return True
    return False

def can_sea_deliver(w,src,dst):
    return bool(src and dst and src.get('is_port') and dst.get('is_port') and src.get('sea_component')==dst.get('sea_component') and src['id']!=dst['id'])

def sea_supply_path(w,u,src,target):
    """Path for a cart starting at src to a city or field unit via sea if needed."""
    dest_site=None;dest_xy=None
    if 'garrison' in target or target.get('is_port') or (target.get('id') in w.cities):
        dest_site=port_city(w,target['id'])
        dest_xy=(target['x'],target['y'])
    else:
        dest_xy=(target['x'],target['y'])
        if target.get('embarked'):
            # Meet at sea: route to the target's current water position, no forced landing.
            embark=src if src.get('is_port') else None
            if embark is None:return None
            path=[]
            land=_walk_to_quay(u,embark)
            if land is None and math.hypot(u['x']-embark['x'],u['y']-embark['y'])<=2000:
                land=[[embark['quay_x'],embark['quay_y']]]
            if land is None:return None
            _append(path,land);_append(path,[list(harbor_of(embark))])
            sea_part=sea_mesh().route(harbor_of(embark),dest_xy)
            if sea_part is None:return None
            return _append(path,sea_part)
        dest_site=_nearest_site(w,*dest_xy)
    if not can_sea_deliver(w,src,dest_site or {}):
        if dest_site is None:return None
    return transit_path(w,u,dest_xy[0],dest_xy[1],embark=src,dest=dest_site)

def command(w,nation,cmd,u):
    op=cmd.get('type')
    members=w.members(u)
    if any(m['battle'] for m in members):raise ValueError('军团交战中')
    if u['kind'] not in ('party','city_cart'):raise ValueError('只有领主队或运输队可以航海')
    if op=='embark':
        city=port_city(w,cmd.get('city')) if cmd.get('city') else _embark_port(w,u)
        if not city or city['nation']!=nation:raise ValueError('须在己方港口登船')
        if not _unit_near_port(u,city,radius=2000):raise ValueError('部队未在港口附近')
        if blockaded(w,city):raise ValueError('港口被封锁，无法出航')
        path=[]
        land=_walk_to_quay(u,city)
        if land is None:raise ValueError('无法到达码头')
        _append(path,land);_append(path,[list(harbor_of(city))])
        for m in members:
            m['via_sea']=True
            m['path']=list(path)
            m['order']={'type':'embark','city':city['id'],'x':city['harbor_x'],'y':city['harbor_y']}
        w.emit('embarked',f"{w.unit_name(u)}在{city['name']}登船",nation=nation,unit=u['id'],city=city['id'],important=True)
        return {'ok':True}
    if op=='disembark':
        if not at_sea(u) and sea_mesh().face(u['x'],u['y']) is None:
            raise ValueError('部队不在海上')
        site=landing_site(w,cmd.get('city') or cmd.get('target') or cmd.get('destination')) if cmd.get('city') or cmd.get('target') or cmd.get('destination') else _nearest_site(w,u['x'],u['y'])
        if not site or site.get('sea_component') is None:raise ValueError('附近没有可登陆地点')
        if site.get('is_port') and site['nation']==nation and blockaded(w,site):
            # Own blockaded port: allow disembark only onto the quay to contest, still permitted.
            pass
        dest_x,dest_y=(site['x'],site['y'])
        path=transit_path(w,u,dest_x,dest_y,dest=site)
        if path is None:raise ValueError('无法登陆')
        for m in members:
            m['via_sea']=True
            m['path']=list(path)
            m['order']={'type':'disembark','city':site['id'],'x':dest_x,'y':dest_y}
        w.emit('landing',f"{w.unit_name(u)}前往{site['name']}登陆",nation=nation,unit=u['id'],city=site.get('id'),important=True)
        return {'ok':True}
    if op=='sail':
        dest=None
        if cmd.get('destination') or cmd.get('target') or cmd.get('city'):
            sid=cmd.get('destination') or cmd.get('target') or cmd.get('city')
            dest=landing_site(w,sid)
            if not dest:raise ValueError('目的地不是港口或沿海定居点')
            dest_x,dest_y=dest['x'],dest['y']
        else:
            dest_x,dest_y=cmd.get('x'),cmd.get('y')
            if type(dest_x) is not int or type(dest_y) is not int:raise ValueError('坐标无效')
            dest=_nearest_site(w,dest_x,dest_y)
        embark=None if at_sea(u) else _embark_port(w,u,dest)
        if not at_sea(u):
            if embark is None:raise ValueError('附近没有可用的己方港口')
            if blockaded(w,embark) and not _unit_near_port(u,embark) and not at_sea(u):
                raise ValueError('出发港口被封锁，无法出航')
            if blockaded(w,embark) and _unit_near_port(u,embark):
                raise ValueError('出发港口被封锁，无法出航')
        path=transit_path(w,u,dest_x,dest_y,embark=embark,dest=dest)
        if path is None:raise ValueError('海路不可达')
        for m in members:
            m['via_sea']=True
            m['path']=list(path)
            m['order']={'type':'sail','x':dest_x,'y':dest_y,'destination':dest['id'] if dest else None,
                        'embark':embark['id'] if embark else None}
        label=dest['name'] if dest else f'({dest_x},{dest_y})'
        w.emit('sailed',f"{w.unit_name(u)}走海路前往{label}",nation=nation,unit=u['id'],important=True)
        return {'ok':True}
    raise ValueError('未知航海命令')

def observe(w,obs,nation):
    if not enabled(w):return obs
    refresh(w)
    obs.setdefault('logistics_limits',{})
    obs['navy']=dict(enabled=True,rules=w.cfg.get('navy_rules','v1'),
                     ship_speed=ship_speed(w),port_access=w.cfg.get('port_access',PORT_ACCESS),
                     blockade_radius=w.cfg.get('blockade_radius',BLOCKADE_RADIUS),
                     commands=('embark','disembark','sail'))
    if nation is not None and w.cfg.get('frontier_only'):
        extra=sorted({c['id'] for c in w.cities.values() if c.get('is_port') and w.hostile(nation,c['nation']) and can_sea_siege(w,nation,c['id'])})
        if extra:
            obs['frontier_targets']=sorted(set(obs.get('frontier_targets') or [])|set(extra))
            obs['sea_front_targets']=extra
    return obs

def battle_clear(w,a,b):
    """Whether two units have a clear line for contact. None means use land default."""
    if not enabled(w):return None
    sa=at_sea(a) or sea_mesh().face(a['x'],a['y']) is not None
    sb=at_sea(b) or sea_mesh().face(b['x'],b['y']) is not None
    if sa and sb:
        return sea_mesh().clear_segment(a,b)
    if sa or sb:
        # Ship vs land only in a harbor/landing zone of some coastal site.
        sea_u,land_u=(a,b) if sa else (b,a)
        for site in list(w.cities.values())+list(w.villages.values()):
            if not (site.get('is_port') or site.get('is_coastal')):continue
            if in_harbor_zone(w,sea_u,site) and (_unit_near_port(land_u,site,radius=2000) or in_harbor_zone(w,land_u,site)):
                return True
        return False
    return None
