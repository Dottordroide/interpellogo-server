import os, unittest, tempfile
from pathlib import Path
from unittest.mock import patch, Mock
import collector as c
from discovery import discover
from coverage42 import Health, error_kind
from improvements44 import alternate_sources, origin_family, portal_index_url, portal_document_url, js_shell
from improvements43 import AUDIT

def src(url,region='Emilia Romagna',province='Modena',kind='html',school='Demo'):
    return dict(url=url,region=region,province=province,school=school,kind=kind)

class NonHTML(unittest.TestCase):
    def test_candidate_predicate_always_boolean(self):
        for title,answer in [('Interpello docente A045',True),('Ricerca urgente di insegnanti per supplenze',False),('Esito interpello A045',False),('x',False)]:
            self.assertIs(c.candidate_title(title),answer)
        self.assertEqual(sum(c.candidate_title(t) for t in ['Interpello A045','Ricerca personale docente']),1)
    def test_alternate_ata(self):
        self.assertTrue(c.alternate_title('Ricerca urgente di assistente amministrativo'))
        self.assertTrue(c.evidence_role('Ricerca assistente tecnico'))
        self.assertFalse(c.alternate_title('Esito ricerca di assistente amministrativo'))
    def test_hour_first_deadline(self):
        self.assertEqual(c.deadline('Scadenza interpello ore 10.30 del 04/01/2099'),'2099-01-04T10:30')
        self.assertEqual(c.deadline('Inizio incarico ore 10.30 del 04/01/2099'),'')
    def test_dns_kind(self):
        self.assertEqual(error_kind('[Errno -5] No address associated with hostname'),'dns')
        self.assertEqual(error_kind('Archivio richiede JavaScript'),'js_required')
    def test_family(self):
        self.assertEqual(origin_family('https://re.istruzioneer.gov.it/a'),origin_family('https://mo.istruzioneer.gov.it/b'))
        self.assertNotEqual(origin_family('https://mo.istruzioneer.gov.it/'),origin_family('https://www.school.edu.it/'))
    def test_recovery_diverse(self):
        with tempfile.TemporaryDirectory() as d:
            h=Health(Path(d)/'state',now=1000000)
            bad=src('https://mo.istruzioneer.gov.it/',kind='office')
            more=src('https://fe.istruzioneer.gov.it/',kind='office')
            info=src('https://notices.edu.it/info',kind='regional_info')
            school=src('https://one.edu.it/');school2=src('https://two.edu.it/')
            h.record(bad,'timeout')
            options=[more,info,school,school2,src('https://www.mo.istruzioneer.gov.it/another')]
            picked=alternate_sources(options,[bad],h,2)
            self.assertEqual({s['url'] for s in picked},{school['url'],school2['url']})
    def test_region_memory(self):
        with tempfile.TemporaryDirectory() as d:
            h=Health(Path(d)/'state',now=1000000);h.mark_regions(['Lazio','Emilia Romagna'],['Lazio']);h.save()
            fresh=Health(h.path,now=h.now+1)
            self.assertEqual(fresh.missed_regions(),{'Emilia Romagna'})
            fresh.mark_regions(['Emilia Romagna'],['Emilia Romagna'])
            self.assertEqual(fresh.missed_regions(),set())
    def test_portal_input_allowlist(self):
        self.assertTrue(portal_index_url('https://interpelloweb.it/interpelli-supplenze/istituto/MOIC85100D/'))
        self.assertFalse(portal_index_url('https://evil.example/interpelli-supplenze/istituto/MOIC85100D/'))
        self.assertFalse(portal_index_url('https://interpelloweb.it/interpelli-supplenze/'))
        good='https://interpelloweb.it/interpelli-supplenze/download/interpelloweb/?cgw_docid=22&cgw_id=3'
        self.assertTrue(portal_document_url(good))
        self.assertFalse(portal_document_url(good+'&password=secret'))
        self.assertFalse(portal_document_url(good.replace('interpelloweb.it/','evil.example/')))
    def test_js_shell(self):
        msg='Se stai vedendo questo messaggio significa che JavaScript non è abilitato nel tuo browser, per favore abilita JS per far funzionare questo sito.'
        self.assertTrue(js_shell('https://nuvola.madisoft.it/interpelli/ABC',msg))
        self.assertFalse(js_shell('https://school.edu.it/',msg))
        self.assertFalse(js_shell('https://nuvola.madisoft.it/interpelli/ABC',msg,True))
    @patch.dict(os.environ,TAVILY_API_KEY='')
    @patch('discovery.requests.post')
    def test_missing_key(self,post):
        stats={};self.assertEqual(discover('https://worker.example','x',[],stats),[])
        self.assertEqual(stats['webStatus'],'missing_key');post.assert_not_called()
    @patch.dict(os.environ,TAVILY_API_KEY='mock')
    @patch('discovery.requests.post')
    @patch('discovery.search')
    def test_used_slot(self,search,post):
        post.return_value.json.return_value={'slot':None};stats={}
        self.assertEqual(discover('https://worker.example','x',[],stats),[])
        self.assertEqual(stats['webStatus'],'slot_already_used');self.assertEqual(stats['webQueries'],0)
        search.assert_not_called();self.assertIn('UTC',stats['webNextWindowUTC'])
    @patch.dict(os.environ,TAVILY_API_KEY='mock')
    @patch('discovery.requests.post')
    def test_reserve_error(self,post):
        from requests.exceptions import Timeout
        post.side_effect=Timeout('secret-key-do-not-log');stats={}
        self.assertEqual(discover('https://worker.example','x',[],stats),[])
        self.assertEqual(stats['webStatus'],'reserve_error');self.assertEqual(stats['webErrorKinds'],{'timeout':1})
        self.assertNotIn('secret-key',str(stats))
    @patch.dict(os.environ,TAVILY_API_KEY='mock',ENABLE_ONLINE_AI='0')
    @patch('discovery.search')
    @patch('discovery.requests.post')
    def test_query_errors(self,post,search):
        from requests.exceptions import HTTPError,Timeout
        resp=Mock();resp.status_code=429
        post.return_value.json.return_value={'slot':0}
        search.side_effect=[HTTPError('private',response=resp),[],Timeout('private'),[],[]]
        stats={};self.assertEqual(discover('https://worker.example','x',[],stats),[])
        self.assertEqual(stats['webStatus'],'partial');self.assertEqual(stats['webErrorKinds'],{'http_429':1,'timeout':1})
        self.assertEqual(len(stats['webQueryOutcomes']),5);self.assertEqual(stats['webQueries'],5)
        self.assertNotIn('private',str(stats))

class OfficeLogic(unittest.TestCase):
    def setUp(self):AUDIT.clear()
    def test_mixed_queue_regression(self):
        # Reproduce the exact production failure: None returned by the old
        # predicate for an alternative title caused sum(int, None).
        source=src('https://office.example/interpelli/',kind='office')
        client=Mock();client.get.return_value=(b'',source['url'])
        mixed=[('https://office.example/one','Interpello A045 docente'),('https://office.example/two','Ricerca urgente di insegnanti per supplenze A047')]
        empty=Mock();empty.select.return_value=[]
        docs=[('https://office.example/active.pdf','','Avviso di interpello per supplenza docente A047. Scadenza: 20/12/2099 ore 10:30.'),
              ('https://office.example/expired.pdf','','Avviso di interpello per supplenza docente A047. Scadenza: 20/12/2000 ore 10:30.')]
        with patch('collector.BeautifulSoup',return_value=empty),patch('collector.parse_links',return_value=(mixed,[])),patch('collector.office_index_links',return_value=[]),patch('collector.archive_next',return_value=[]),patch('collector.office_documents',side_effect=[[],docs]),patch.object(c.AI,'model',None):
            self.assertEqual(len(c.scan_office(source,client)),1)
        self.assertEqual(AUDIT.snapshot()['aiAlternativeLinksRead'],1)
        self.assertEqual(AUDIT.snapshot()['alternativeAccepted'],1)
        self.assertEqual(AUDIT.snapshot()['aiAlternativeRejectedQualification'],1)

class HTML(unittest.TestCase):
    def setUp(self):AUDIT.clear()
    def test_contextual_article(self):
        html=b'<article><h2>Interpello docente A045</h2><a href="/notice">Leggi tutto</a></article>'
        with patch.object(c.AI,'model',None):
            found,_=c.parse_links(html,'https://school.edu.it/')
        self.assertIn(('https://school.edu.it/notice','Interpello docente A045'),found)
    def test_strong_low_score_rescue(self):
        fake=Mock();fake.ready=True;fake.scores.side_effect=lambda kind,texts:{t[:700]:(0.10,-0.2) for t in texts}
        html=b'<a href="/one">Ricerca docente per supplenza A047</a><a href="/two">Ricerca urgente di insegnanti per supplenze</a>'
        with patch('collector.AI',fake):found,_=c.parse_links(html,'https://school.edu.it/')
        self.assertEqual(found,[('https://school.edu.it/one','Ricerca docente per supplenza A047')])
        self.assertEqual(AUDIT.snapshot()['aiStrongTitleRescued'],1)
    def test_portal_closed_and_pdf(self):
        url='https://interpelloweb.it/interpelli-supplenze/istituto/MOIC85100D/'
        doc='https://interpelloweb.it/interpelli-supplenze/download/interpelloweb/?cgw_docid=22&cgw_id=3'
        closed='https://interpelloweb.it/interpelli-supplenze/download/interpelloweb/?cgw_docid=33&cgw_id=3'
        html=('<main><article><p>Interpello A045 candidatura entro il giorno 10/01/2099</p><a href="'+doc.replace('&','&amp;')+'">avviso.pdf</a></article>'
              '<article><p>Termine presentazione candidatura scaduto</p><a href="'+closed.replace('&','&amp;')+'">vecchio.pdf</a></article></main>').encode()
        client=Mock();client.get.side_effect=lambda url0,*a:(html,url0) if url0==url else (b'%PDF-test',url0)
        with patch('collector.pdf_text',return_value='Avviso di interpello per supplenza docente A045. Scadenza candidature: 10/01/2099 ore 10:30.'):
            rows=c.scan_public_portal(src(url,kind='portal'),client)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['url'],doc)
        self.assertEqual(client.get.call_count,2);self.assertEqual(AUDIT.snapshot()['portalClosedSkipped'],1)

if __name__=='__main__':unittest.main()
