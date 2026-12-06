import unittest
from datetime import date
from unittest.mock import patch
import fetch_rewards as f

# Synthetic HTML is used only for unit testing, never for reward output.
U='https://seaside-escape.onelink.me/aNFL/TESTONLY'

def page(heading, day='6 December 2026', amount='25 free energy points', url=U):
    return f'<h1>Seaside Escape</h1><h2>{heading}</h2><table><tr><td>{day}</td><td>{amount}</td><td><a href="{url}">Collect</a></td></tr></table>'

class Tests(unittest.TestCase):
    def test_alucare(self):
        r=f.parse('Alucare',page('List of free energy links','06/12/2026'))[0]
        self.assertEqual((r['date'],r['energy'],r['status']),('2026-12-06',25,'source_listed'))
    def test_mobi_expired(self):
        r=f.parse('Mobi.gg',page("Today's Seaside Escape free energy links")+page('Expired Seaside Escape links'))
        self.assertEqual([x['status'] for x in r],['source_listed','reported_expired'])
        self.assertEqual(f.merge(r,date(2026,12,6))[0]['status'],'reported_expired')
    def test_duplicates_and_conflicts(self):
        a=f.parse('Alucare',page('Free energy links','05/12/2026'))
        b=f.parse('Mobi.gg',page('Today links',amount='50 free energy points'))
        r=f.merge(a+a+b,date(2026,12,6))
        self.assertEqual(len(r),1); self.assertEqual(len(r[0]['observations']),2)
        self.assertTrue(r[0]['metadata_conflict']); self.assertIsNone(r[0]['energy']); self.assertFalse(r[0]['redemption_verified'])
    def test_url(self):
        for x in [U+'?x=1',U.replace('https','http'),U.replace('.me','.me.evil.com'),U+'#x']:
            self.assertFalse(f.valid_url(x))
        self.assertTrue(f.valid_url(U))
    def test_unknown_layout(self):
        with self.assertRaises(ValueError): f.parse('Mobi.gg',page('Other links'))
    def test_dates(self):
        self.assertEqual(f.read_date('Dec 6, 2026'),'2026-12-06'); self.assertIsNone(f.read_date('31/02/2026'))
    def test_robots_block(self):
        with patch.object(f,'download',return_value='User-agent: *\nDisallow: /') as get:
            with self.assertRaises(PermissionError): f.fetch('Alucare')
            self.assertEqual(get.call_count,1)
    def test_robots_invalid(self):
        with patch.object(f,'download',return_value='<html>Blocked</html>'):
            with self.assertRaises(ValueError): f.fetch('Alucare')
    def test_missing_amount(self):
        r=f.parse('Mobi.gg',page('Today links',amount='gift'))[0]
        self.assertIsNone(r['energy'])

if __name__=='__main__': unittest.main()
