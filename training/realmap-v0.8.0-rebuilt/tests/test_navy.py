"""Small navy validation: sea routes, port landings, sea supply and blockade.

These tests prove the core loop, not a match matrix. Keep them short.
"""
import unittest
from aiwar.engine import World
from aiwar.real_map import mesh
from aiwar import navy


def short_world(**extra):
    cfg=dict(mode='realmap',nations=['vlandia','aserai'],bandit_cap=0,auto_city_service=False,
             culture_traits=False,militia_mobilization=False,navy_enabled=True)
    cfg.update(extra)
    return World(11,cfg)


class SeaMeshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sea=navy.sea_mesh()
        cls.sea.bind_land()

    def test_two_navigable_seas(self):
        self.assertEqual(sorted(self.sea.navigable),[0,1])
        self.assertGreaterEqual(self.sea.component_size[0],3000)
        self.assertGreaterEqual(self.sea.component_size[1],300)
        self.assertNotIn(2,self.sea.navigable)

    def test_ocean_route_connects_distant_water_points(self):
        # A west-coast water face and a south-coast water face on the ocean.
        west=next(i for i,c in self.sea.centers.items() if self.sea.component[i]==0 and c[0]<300000)
        south=next(i for i,c in self.sea.centers.items() if self.sea.component[i]==0 and c[1]<250000 and c[0]>400000)
        path=self.sea.route(self.sea.centers[west],self.sea.centers[south])
        self.assertIsNotNone(path)
        self.assertGreater(len(path),3)
        for x,y in path:
            self.assertIsNotNone(self.sea.face(x,y), (x,y))

    def test_land_route_still_rejects_open_water(self):
        m=mesh()
        water=next(iter(self.sea.centers.values()))
        # A walkable land point near Charas' region should not path onto open water.
        land=next(iter(m.centers.values()))
        unit=dict(id='tmp',x=land[0],y=land[1])
        self.assertIsNone(m.route(unit,water[0],water[1]))


class PortAndTransitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w=short_world()

    def test_known_coastal_towns_are_ports(self):
        ports={c['id']:c for c in self.w.cities.values() if c.get('is_port')}
        # Vlandian and Aserai coastal towns that sit close to the ocean.
        for sid in ('town_V7','town_V8','town_V5','town_A6','town_A4','town_A1'):
            self.assertIn(sid,ports, msg=f'{sid} {self.w.cities[sid]["name"]} should be a port')
            self.assertEqual(ports[sid]['sea_component'],0)
        # Inland towns should not be ports.
        for sid in ('town_V2','town_A3','town_A5'):
            if sid in self.w.cities:
                self.assertFalse(self.w.cities[sid].get('is_port'), self.w.cities[sid]['name'])

    def test_eastern_sea_is_a_separate_theater(self):
        # Husn Fulq is on the eastern sea, not the ocean.
        c=self.w.cities['town_A2']
        self.assertTrue(c.get('is_port'), c['name'])
        self.assertEqual(c['sea_component'],1)
        ocean=next(x for x in self.w.cities.values() if x.get('is_port') and x['sea_component']==0)
        self.assertIsNone(navy.transit_path(self.w,dict(id='t',x=c['x'],y=c['y'],embarked=False,nation=c['nation']),
                                           ocean['x'],ocean['y'],embark=c,dest=ocean))

    def test_sail_uses_sea_and_lands_at_destination_port(self):
        w=short_world()
        src=w.cities['town_V7']  # Charas
        dst=w.cities['town_A6']  # Sanala
        self.assertTrue(src['is_port'] and dst['is_port'])
        self.assertNotIn(dst['id'],src['neighbors'])
        self.assertFalse(w.can_siege(src['nation'],dst['id']))
        party=next(u for u in w.units.values() if u['kind']=='party' and u['nation']==src['nation'])
        party.update(x=src['x'],y=src['y'],path=[],order=None,food=party['food'] or 300000)
        out=w.command(src['nation'],{'type':'sail','unit':party['id'],'destination':dst['id']})
        self.assertTrue(out.get('ok'), out)
        self.assertTrue(party.get('via_sea'))
        self.assertTrue(party['path'])
        saw_sea=False
        # 400 hours is a short cap; ship speed 2000 should finish a regional crossing sooner.
        for _ in range(400):
            w.step(1)
            if party.get('embarked'):
                saw_sea=True
                self.assertTrue(w.position_passable(party['x'],party['y']))
                # Land mesh must not contain an embarked unit in open water.
                self.assertIsNone(mesh().face(party['x'],party['y']))
            if not party.get('path') and not party.get('embarked'):
                break
        self.assertTrue(saw_sea)
        self.assertFalse(party.get('embarked'))
        self.assertLessEqual(navy.military_distance(party,dst) if hasattr(navy,'military_distance') else __import__('math').hypot(party['x']-dst['x'],party['y']-dst['y']), 2000)
        self.assertTrue(w.can_siege(src['nation'],dst['id'],party))
        siege=w.command(src['nation'],{'type':'siege','unit':party['id'],'target':dst['id']})
        self.assertTrue(siege.get('ok'), siege)

    def test_sea_supply_and_blockade(self):
        w=short_world()
        src=w.cities['town_V7']
        dst=w.cities['town_V8']
        # If these two happen to be land supply neighbors, pick a farther Vlandian port.
        if dst['id'] in src.get('supply_neighbors',[]):
            dst=next(c for c in w.cities.values() if c['nation']==src['nation'] and c.get('is_port')
                     and c['id']!=src['id'] and c['id'] not in src.get('supply_neighbors',[])
                     and c['sea_component']==src['sea_component'])
        self.assertNotIn(dst['id'],src.get('supply_neighbors',[]))
        out=w.command(src['nation'],{'type':'dispatch','city':src['id'],'destination':dst['id'],'mission':'deliver','food':20000})
        self.assertTrue(out.get('ok'), out)
        cart=w.units[out['unit']]
        self.assertTrue(cart.get('via_sea'))
        saw_sea=False
        for _ in range(400):
            w.step(1)
            if cart.get('id') not in w.units:
                break
            if cart.get('embarked'):
                saw_sea=True
            if cart.get('phase')=='return' or not cart.get('path') and cart.get('phase')!='outbound':
                if cart.get('phase')=='return' or cart.get('cargo_food')==0:
                    break
        self.assertTrue(saw_sea or cart.get('phase') in ('return','idle') or cart.get('id') not in w.units)

        # Fresh world for blockade: a hostile embarked party sitting on the destination harbor.
        w=short_world()
        src=w.cities['town_V7']
        dst=next(c for c in w.cities.values() if c['nation']==src['nation'] and c.get('is_port')
                 and c['id']!=src['id'] and c['sea_component']==src['sea_component']
                 and c['id'] not in src.get('supply_neighbors',[]))
        enemy=next(u for u in w.units.values() if u['kind']=='party' and u['nation']!=src['nation'])
        enemy.update(x=dst['harbor_x'],y=dst['harbor_y'],embarked=True,path=[],order=None)
        navy.refresh(w)
        self.assertTrue(navy.blockaded(w,dst))
        out=w.command(src['nation'],{'type':'dispatch','city':src['id'],'destination':dst['id'],'mission':'deliver','food':20000})
        self.assertFalse(out.get('ok'), out)
        self.assertIn('封锁', out.get('error',''))



class NordNationTests(unittest.TestCase):
    def test_nord_initializes_as_ninth_nation_with_shore_access(self):
        w=World(11,dict(mode='realmap',bandit_cap=0,auto_city_service=False,
                        culture_traits=False,militia_mobilization=False,navy_enabled=True))
        self.assertEqual(w.cfg['nations'][-1],'nord')
        self.assertEqual(len(w.nations),9)
        nord=next(n for n in w.nations.values() if n['kingdom']=='nord')
        self.assertEqual(nord['name'],'诺德')
        self.assertEqual(nord['culture'],'nord')
        self.assertEqual(sum(c['nation']==nord['id'] for c in w.cities.values()),13)
        self.assertEqual(sum(v['nation']==nord['id'] for v in w.villages.values()),34)
        clans=[c for c in w.map_clans.values() if c['kingdom']=='nord']
        self.assertEqual(len(clans),9)
        by_id={c['id']:c for c in clans}
        self.assertEqual(by_id['clan_nord_1']['name'],'Throsniring')
        self.assertEqual(by_id['clan_nord_1']['tier'],6)
        self.assertEqual(by_id['clan_nord_1']['initial_home_settlement'],'town_N1')
        self.assertEqual(sorted(by_id['clan_nord_1']['owned_city_ids']),['castle_N8','town_N3'])
        parties=sum(u['nation']==nord['id'] and u['kind']=='party' for u in w.units.values())
        self.assertEqual(parties,sum(c['party_slots'] for c in clans))
        self.assertEqual(parties,18)
        # Ruling clan is the XML kingdom owner match (clan_nord_1).
        self.assertEqual(w.map_clans[str(nord['ruler_clan'])]['id'],'clan_nord_1')
        # Parties spawn at the XML home even when another Nord clan owns that fief.
        home=w.cities['town_N1']
        self.assertTrue(any(u['kind']=='party' and u['nation']==nord['id'] and u['clan']==next(
            int(i) for i,c in w.map_clans.items() if c['id']=='clan_nord_1')
            and u['x']==home['x'] and u['y']==home['y'] for u in w.units.values()))
        nord_cities=[c for c in w.cities.values() if c['nation']==nord['id']]
        ports=[c['id'] for c in nord_cities if c.get('is_port')]
        landings=[v['id'] for v in w.villages.values() if v['nation']==nord['id'] and v.get('is_coastal')]
        # Nord is a coastal kingdom; at least some towns/castles must be ports, and some villages coastal landings.
        self.assertTrue(ports, 'Nord should have at least one derived port')
        self.assertTrue(landings, 'Nord should have at least one coastal landing village')
        for sid in ports:
            self.assertIn(w.cities[sid]['sea_component'], (0,1))
        w.check()



if __name__=='__main__':
    unittest.main()
