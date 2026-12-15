"""Small, synthetic map and timetable checks. No network or running server needed."""
import json
import unittest
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from . import local_maps, transit


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name) / 'local_sources' / 'example'
        self.folder.mkdir(parents=True)
        city = 'municipality-example'
        stops = [dict(code=code, name='Station', geometry=dict(type='Point', coordinates=[lon, 32.99]))
                 for code, lon in [('001', 35.69), ('002', 35.6902), ('003', 35.5)]]
        self.capture = self.folder / 'geography.json'
        self.capture.write_text(json.dumps(dict(city=city, bus=dict(date='2026-12-01', stops=stops,
            source='https://www.govmap.gov.il/?lay=20'))))
        ring = [[264000,766000],[266000,766000],[266000,767000],[264000,767000],[264000,766000]]
        self.edition = dict(city=city, inputs=dict(geography=sha256(self.capture.read_bytes()).hexdigest()),
            itm_bounds=[[ring]], atlas=dict(objects={}, labels={'schools':'Schools'}, near={'a':{'transport':['bus-002']}}))
        self.feed = self.folder / 'fixture.zip'
        with ZipFile(self.feed, 'w') as out:
            out.writestr('stops.txt', 'stop_id,stop_code,stop_lon,stop_lat\nA,001,35.69,32.99\n'
                         'B,002,35.6902,32.99\nC,003,35.51,32.99\n')
            out.writestr('calendar.txt','service_id,tuesday,start_date,end_date\nx,1,20261201,20261231\n'
                         'y,1,20261201,20261231\n')
            out.writestr('calendar_dates.txt','service_id,date,exception_type\ny,20261215,2\nz,20261215,1\n')
            out.writestr('routes.txt','route_id,route_short_name,route_type\nr,7,3\n')
            out.writestr('trips.txt','trip_id,service_id,route_id,trip_headsign\n'
                         '1,x,r,West\n2,y,r,Removed\n3,z,r,East\n4,x,r,\n')
            out.writestr('stop_times.txt','trip_id,stop_id,pickup_type,stop_headsign\n'
                         '1,A,0,Via park\n1,B,1,\n1,B,2,\n2,A,0,\n3,A,0,\n4,A,0,\n')

    def test_calendar_headsigns_and_moved_platform(self):
        data = transit.directions(self.capture, self.feed, date(2026,12,15))
        self.assertEqual(data['stops'], {
            '001':dict(stop_id='A',departures=[('7',''), ('7','East'), ('7','Via park')]),
            '002':dict(stop_id='B',departures=[])})

    def test_stale_schedule_does_not_hide_stops_or_change_recommendations(self):
        (self.folder/'bus-directions.json').write_text(json.dumps({
            'city':self.edition['city'], 'geography_sha256':'outdated', 'stops':{'001':{}}}))
        transit.add_transport(self.edition,self.folder)
        atlas = self.edition['atlas']
        self.assertEqual(atlas['transport_inventory']['ids'],['bus-001','bus-002'])
        self.assertNotIn('departures',atlas['objects']['bus-001'])
        self.assertEqual(atlas['near'],{'a':{'transport':['bus-002']}})

    def test_different_source_digest(self):
        self.capture.write_bytes(self.capture.read_bytes()+b'\n')
        transit.add_transport(self.edition,self.folder)
        self.assertNotIn('transport_inventory',self.edition['atlas'])

    def test_distinct_ids_at_one_point_and_out_of_scope(self):
        row = dict(name='School', layer='schools', lon=35.69, lat=32.99)
        info = dict(date='2026-12-01', source='Schools', url='https://www.govmap.gov.il/?lay=17')
        (self.folder/'extra-places.json').write_text(json.dumps(dict(city=self.edition['city'],
            geography=self.edition['inputs']['geography'], sources={'schools':info},
            points={'a':row,'b':row,'c':dict(row,lon=35.5)})))
        with patch.object(local_maps,'HERE',self.folder.parents[1]):
            local_maps.complete_directory(self.edition)
        self.assertEqual(set(self.edition['atlas']['directory_points']),{'a','b'})


if __name__ == '__main__':
    unittest.main()
