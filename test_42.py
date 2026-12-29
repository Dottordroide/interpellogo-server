import os, tempfile, unittest, csv, io, contextlib, time
from pathlib import Path
from unittest.mock import patch
from coverage42 import Health
from net42 import redirect_allowed,https_candidate
from candidature import contacts
from discovery import daily_queries
from collector import Client, source_list, REGIONS, region_name, parse_links, office_index_links
import collector as c

def source(url,region='Lazio',kind='html'):
    return dict(url=url,region=region,province='Roma',school='Demo',kind=kind)

class Coverage(unittest.TestCase):
    def test_all_regions_without_registry(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(__file__).parent.resolve()
            old=Path.cwd()
            try:
                os.chdir(d)
                for name in ('sources.csv','sources_reference.csv','uffici41.csv','fonti42.csv'):
                    if (root/name).exists():(Path(d)/name).write_bytes((root/name).read_bytes())
                # A curated plan must be independent of missing school records.
                with patch.dict(os.environ,{'SOURCE_STATE_PATH':str(Path(d)/'state.json')}),contextlib.redirect_stdout(io.StringIO()):
                    rows=source_list()
                self.assertEqual({s['region'] for s in rows if s['region']},set(REGIONS))
            finally:os.chdir(old)
    def test_backoff_persists(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'state.json';s=source('https://x.edu.it')
            h=Health(f,now=1000000);h.record(s,'403 Client Error');h.save()
            h=Health(f,now=1000001);self.assertFalse(h.due(s));self.assertEqual(h.entry(s)['status'],'403')
            h=Health(f,now=1100000);self.assertTrue(h.due(s));h.record(s)
            self.assertTrue(h.due(s))
    def test_no_repeat_when_unchecked_remain(self):
        with tempfile.TemporaryDirectory() as d:
            h=Health(Path(d)/'x',now=1000000)
            schools=[source(f'https://r{i}-{j}.edu.it/',r) for i,r in enumerate(REGIONS) for j in range(10)]
            one=h.school_batch(schools,60,1,region_name)
            for s in one:h.record(s)
            h.now+=1800
            two=h.school_batch(schools,60,2,region_name)
            self.assertEqual(len(one),60);self.assertEqual(len(two),60)
            self.assertEqual(len({s['region'] for s in two}),20)
            self.assertFalse({s['url'] for s in one}&{s['url'] for s in two})
    def test_canonical_is_not_guessed(self):
        with tempfile.TemporaryDirectory() as d:
            h=Health(Path(d)/'s',now=1000000); s=source('https://school.gov.it/')
            h.record(s,canonical='https://school.edu.it/')
            self.assertEqual(h.canonical(s),'https://school.edu.it/')
            h.record(s,canonical='https://other.edu.it/')
            self.assertEqual(h.canonical(s),'')
    def test_fallback_pass_for_unread_region(self):
        with tempfile.TemporaryDirectory() as d:
            first=source('https://first.edu.it/')
            alt=source('https://second.edu.it/')
            def plan():
                c.HEALTH=Health(Path(d)/'state.json',now=1000000)
                c.FALLBACKS=[alt];return [first]
            def scanner(s):
                if s['url']==first['url']:raise ValueError('403')
                return []
            with patch.dict(os.environ,DRY_RUN='1',ENABLE_AI='0'),patch('collector.source_list',side_effect=plan),patch('collector.scan',side_effect=scanner) as scan,contextlib.redirect_stdout(io.StringIO()) as out:
                c.main()
            self.assertEqual(scan.call_count,2);self.assertIn("'fallbackAttempts': 1",out.getvalue())
    def test_region_aliases(self):
        self.assertEqual(region_name("Friuli-Venezia Giulia"),"Friuli Venezia Giulia")
        self.assertEqual(region_name("Valle d’Aosta"),"Valle d'Aosta")

class Network(unittest.TestCase):
    def setUp(self):
        Client._robots.clear(); Client._robot_errors.clear();Client._canonical.clear()
    def test_alias_only(self):
        self.assertTrue(redirect_allowed('https://school.gov.it','https://www.school.edu.it/a'))
        self.assertTrue(redirect_allowed('https://school.edu.it','https://www.school.edu.it/a'))
        self.assertFalse(redirect_allowed('https://school.edu.it','https://other.edu.it/a'))
        self.assertFalse(redirect_allowed('https://school.edu.it','http://school.edu.it/a'))
        self.assertFalse(redirect_allowed('https://school.edu.it','https://school.edu.it@evil.com'))
        self.assertFalse(redirect_allowed('https://school.edu.it','https://school.edu.it:81'))
        self.assertEqual(https_candidate('http://school.edu.it/a.pdf'),'https://school.edu.it/a.pdf')
    def test_redirect_respects_destination_robots(self):
        calls=[]
        def raw(self,url,maxbytes):
            calls.append(url)
            if url.endswith('/robots.txt'):
                return (b'User-agent: *\nDisallow: /blocked' if 'www.' in url else b'User-agent: *\nDisallow:',url)
            return None,'https://www.school.edu.it/blocked'
        with patch('collector.public',side_effect=lambda u:u),patch.object(Client,'raw',raw),patch('collector.time.sleep'):
            with self.assertRaisesRegex(ValueError,'robots.txt non consente'):
                Client().get('https://school.edu.it/path')
        self.assertNotIn('https://www.school.edu.it/blocked',calls)
        self.assertIn('https://www.school.edu.it/robots.txt',calls)
    def test_same_host_redirect_respects_robots(self):
        calls=[]
        def raw(self,url,maxbytes):
            calls.append(url)
            if url.endswith('/robots.txt'):return b'User-agent: *\nDisallow: /blocked',url
            return None,'https://school.edu.it/blocked'
        with patch('collector.public',side_effect=lambda u:u),patch.object(Client,'raw',raw),patch('collector.time.sleep'):
            with self.assertRaisesRegex(ValueError,'robots.txt non consente'):Client().get('https://school.edu.it/path')
        self.assertNotIn('https://school.edu.it/blocked',calls)
    def test_canonical_success(self):
        def raw(self,url,maxbytes):
            if url.endswith('/robots.txt'):return b'User-agent: *\nDisallow:',url
            if 'www.' not in url:return None,'https://www.school.edu.it/path'
            return b'notice',url
        with patch('collector.public',side_effect=lambda u:u),patch.object(Client,'raw',raw),patch('collector.time.sleep'):
            self.assertEqual(Client().get('https://school.edu.it/path'),(b'notice','https://www.school.edu.it/path'))
        self.assertEqual(Client._canonical['https://school.edu.it/path'],'https://www.school.edu.it/path')
    def test_no_redirect_to_foreign_host(self):
        def raw(self,url,maxbytes):
            if url.endswith('/robots.txt'):return b'User-agent: *\nDisallow:',url
            return None,'https://other.edu.it/notice'
        with patch('collector.public',side_effect=lambda u:u),patch.object(Client,'raw',raw),patch('collector.time.sleep'):
            with self.assertRaisesRegex(ValueError,'non autorizzato'):Client().get('https://school.edu.it/path')

class Submission(unittest.TestCase):
    def test_office_contact_not_candidate(self):
        r=contacts('Avviso candidatura. Segreteria MIIC123456@istruzione.it')
        self.assertEqual(r['email'],'');self.assertEqual(r['officeEmail'],'miic123456@istruzione.it')
    def test_specific_email_with_deadline(self):
        r=contacts('Le candidature dovranno pervenire entro le ore 08:00 del 12 novembre 2099 esclusivamente all’indirizzo anic81600p@istruzione.it')
        self.assertEqual(r['email'],'anic81600p@istruzione.it')
    def test_form_only(self):
        r=contacts('Presentare la domanda esclusivamente tramite la piattaforma https://forms.gle/Example. Per chiarimenti MIIC123456@istruzione.it')
        self.assertEqual((r['method'],r['form'],r['email']),('form','https://forms.gle/Example',''))
    def test_download_not_form(self):
        r=contacts('Inviare la domanda esclusivamente tramite la piattaforma https://school.edu.it/modulo.pdf')
        self.assertEqual(r['method'],'form');self.assertFalse(r['form'])
    def test_ambiguous_alternatives(self):
        self.assertEqual(contacts('Presentare domanda a miic123456@istruzione.it oppure a miic123456@pec.istruzione.it')['method'],'unknown')
    def test_no_portal_undermines_explicit_email(self):
        r=contacts('Trasmettere la candidatura all’indirizzo miic123456@istruzione.it compilando il modulo allegato.')
        self.assertEqual(r['email'],'miic123456@istruzione.it')
    def test_http_pdf_link_upgrades(self):
        self.assertEqual(parse_links(b'<a href="http://school.edu.it/a.pdf">Interpello A045</a>','https://school.edu.it/')[0],[('https://school.edu.it/a.pdf','Interpello A045')])

class OfficeIndex(unittest.TestCase):
    def test_code_archive_link(self):
        html=b'<main><a href="/notice.pdf">A045 - Istituto Demo</a><a href="/model.pdf">Modello per A045</a></main>'
        self.assertEqual(office_index_links(html,'https://office.example/interpelli/'),[('https://office.example/notice.pdf','Interpello A045 - Istituto Demo')])

class Search(unittest.TestCase):
    def test_month_limit_and_all_regions(self):
        self.assertEqual(len(daily_queries(1)),30)
        for q in daily_queries(1)[:20]:self.assertIn('interpelli supplenze',q)
        self.assertLessEqual(31*30,1000)

if __name__=='__main__':unittest.main()
