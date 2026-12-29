import os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, Mock
from bs4 import BeautifulSoup
import collector as c
from discovery import discover, search_domains
from coverage42 import Health, error_kind
from improvements43 import challenge_page, archive_next, replace_aliases, AUDIT

def src(url,region='Lazio',kind='html',province='Roma'):
    return dict(url=url,region=region,province=province,school='Demo',kind=kind)

class NewNonHTML(unittest.TestCase):
    def test_challenge(self):
        self.assertTrue(challenge_page(b'<html><title>One moment, please...</title><p>Please wait while your request is being verified</p></html>'))
        self.assertFalse(challenge_page(b'<html><title>Interpelli</title><p>Documentazione</p></html>'))
        self.assertFalse(challenge_page(b'%PDF-challenge'))
        self.assertEqual(error_kind('Pagina di verifica (challenge page)'),'challenge')
    def test_challenge_backoff(self):
        with tempfile.TemporaryDirectory() as d:
            h=Health(Path(d)/'state',now=1000000);s=src('https://x.edu.it/')
            h.record(s,'Pagina di verifica');self.assertFalse(h.due(s))
            self.assertGreaterEqual(h.entry(s)['next']-h.now,21600)
    def test_alias_exact_root(self):
        a=dict(old_url='https://x.gov.it/',new_url='https://new.edu.it/',school='Nuovo',region='Lazio',province='Roma')
        items,changed=replace_aliases([src('https://X.gov.it'),src('https://www.x.gov.it/news'),src('https://evilx.gov.it/')],[a])
        self.assertEqual(changed,1);self.assertEqual(items[0]['url'],'https://new.edu.it/')
        self.assertEqual(items[1]['url'],'https://www.x.gov.it/news')
        self.assertEqual(items[2]['url'],'https://evilx.gov.it/')
    def test_productivity(self):
        with tempfile.TemporaryDirectory() as d:
            h=Health(Path(d)/'state',now=1000000)
            schools=[src(f'https://s{i}.edu.it/',r) for i,r in enumerate(c.REGIONS)]
            more=[src(f'https://x{i}.edu.it/') for i in range(80)]
            for s in more[:20]:h.record(s,rows=1)
            batch=h.school_batch(schools+more,60,1,c.region_name)
            self.assertEqual(len(batch),60)
            self.assertEqual(len(set(s['region'] for s in batch)),20)
            # 12 additional seats max; one possible regional anchor.
            self.assertLessEqual(sum(h.productive(s) for s in batch),13)
            self.assertGreaterEqual(sum(h.productive(s) for s in batch),12)
            h.record(more[0],'403');self.assertTrue(h.productive(more[0]));self.assertFalse(h.due(more[0]))
            h.save();self.assertEqual(Health(h.path,now=h.now).summary()['productiveSources7d'],20)
    def test_deadline_label(self):
        self.assertEqual(c.deadline('Scadenza candidature: 04/01/2099 ore 12:00'),'2099-01-04T12:00')
        self.assertEqual(c.deadline('Disponibilità fino al 04/01/2099'),'')
    def test_regional_info_no_notices(self):
        with patch('collector.Client') as client:
            client.return_value.get.return_value=(b'anything','https://prov.example/')
            self.assertEqual(c.scan(src('https://prov.example/',kind='regional_info')),[])
            client.return_value.get.assert_called_once()
    def test_domains_by_region(self):
        self.assertEqual(search_domains('interpelli supplenze scuola Lazio',[
            src('https://lazio.edu.it/'),src('https://trento.edu.it/','Trentino Alto Adige')]),['lazio.edu.it'])
    @patch.dict(os.environ,TAVILY_API_KEY='mock',ENABLE_ONLINE_AI='0')
    @patch('discovery.requests.post')
    @patch('discovery.search')
    def test_search_diagnostics(self,search,post):
        post.return_value.json.return_value={'slot':0}
        search.return_value=[{'url':'https://a.edu.it/avviso-supplenza', 'title':'Avviso ricerca docente'},
            {'url':'https://untrusted.com','title':'Interpello'}, {'url':'https://entrate.gov.it/','title':'Interpello tributario'},
            {'url':'https://b.edu.it/menu','title':'Menu'},{'url':'http://c.edu.it/','title':'Interpello'}]
        stats={};pages=discover('https://worker.example','x',[],stats)
        self.assertEqual(len(pages),1);self.assertEqual(search.call_count,5)
        self.assertEqual(stats['webResults'],25);self.assertEqual(stats['webRejectedDomains'],10)
        self.assertEqual(stats['webRejectedURLs'],5);self.assertEqual(stats['webRejectedTitles'],5)
        self.assertEqual(stats['webDuplicateResults'],4);self.assertEqual(stats['webArchiveQueries'],1)
        self.assertEqual(stats['webSkipped'],24)

class NewHTML(unittest.TestCase):
    def setUp(self):AUDIT.clear()
    def test_national_challenge(self):
        client=Mock();client.get.return_value=(b'<title>One moment, please...</title>','https://example.org/nazionali.php')
        with self.assertRaisesRegex(ValueError,'Pagina di verifica'):c.national({'url':'https://example.org/nazionali.php'},client)
        self.assertEqual(AUDIT.snapshot()['nationalChallenge'],1)
    def test_explicit_empty(self):
        client=Mock();client.get.return_value=(b'<main><h1>Interpelli nazionali</h1><p>Nessun interpello disponibile</p></main>','https://example.org/nazionali.php')
        self.assertEqual(c.national({'url':'https://example.org/nazionali.php'},client),[])
        self.assertEqual(AUDIT.snapshot()['nationalExplicitEmpty'],1)
    def test_table_reordered_and_detail_recovery(self):
        table=b'<table><thead><tr><th>CDC / posto</th><th>Scuola / Ufficio</th><th>Provincia</th><th>Regione</th><th>Interpello</th><th>Azione</th></tr></thead><tbody><tr><td>A027</td><td>IC Demo</td><td>Rieti</td><td>Lazio</td><td>ATTIVO</td><td><a href="nazionale_documenti.php?k=demo">Vai</a></td></tr></tbody></table>'
        detail='<main><h1>A027 – Matematica e fisica</h1><p>IC Demo · Rieti · Lazio</p><h2>Documenti dell’interpello</h2><span>ATTIVO</span><p>Disponibilità fino al 30/06/2099</p><div>Scadenza candidature</div><p>04/01/2099 ore 12:30</p></main>'.encode()
        client=Mock();client.get.side_effect=lambda url,*a:(table if 'nazionali.php' in url else detail,url)
        r=c.national({'url':'https://example.org/nazionali.php'},client)
        self.assertEqual(len(r),1);self.assertEqual(r[0]['codes'],'A027');self.assertEqual(r[0]['deadline'],'2099-01-04T12:30')
        self.assertEqual(AUDIT.snapshot()['nationalDetailsRecognized'],1)
    def test_closed_table(self):
        table=b'<tr><td>12/12/2026</td><td>Lazio</td><td>Roma</td><td>IC Demo</td><td>A045</td><td><span>REVOCATO</span> Scadenza: 20/12/2099 ore 10:30</td><td><a href="nazionale_documenti.php?k=demo">Vai</a></td></tr>'
        client=Mock();client.get.side_effect=lambda url,*a:(table,url)
        self.assertEqual(c.national({'url':'https://example.org/nazionali.php'},client),[])
        self.assertEqual(client.get.call_count,1)
    def test_next_page(self):
        soup=BeautifulSoup('<a class="next page-numbers" href="/category/interpelli/page/2/">Successiva</a><a rel="next" href="https://evil.example/category/interpelli/page/2/">Next</a><a rel="next" href="/login">Next</a>','html.parser')
        self.assertEqual(archive_next(soup,'https://office.example/category/interpelli/'),['https://office.example/category/interpelli/page/2/'])
    def test_office_deep(self):
        office=src('https://office.example/category/interpelli/',kind='office')
        client=Mock()
        def get(url,*args):
            if url.endswith('/page/2/'):return b'<a href="/notice">Interpello docente A045</a>',url
            if url.endswith('/notice'):return b'<h1>Interpello docente A045</h1><p>Avviso per supplenza docente, scadenza: 20/12/2099 ore 10:30</p>',url
            return b'<a class="next page-numbers" href="/category/interpelli/page/2/">Successiva</a>',url
        client.get.side_effect=get
        self.assertEqual(len(c.scan_office(office,client)),1)
        self.assertEqual(AUDIT.snapshot()['officeArchivePages'],1)

if __name__=='__main__':unittest.main()
