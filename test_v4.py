import os,unittest
from unittest.mock import patch,Mock
from candidature import contacts
from discovery import discover, QUERIES
from collector import qualify,document_text
class Cases(unittest.TestCase):
 def test_email(self):
    t='Inviare la candidatura a scuola@esempio.edu.it con curriculum e documento di identità. Oggetto: «Classe A045»'
    r=contacts(t)
    self.assertEqual((r['method'],r['email'],r['documents'],r['subjectHint']),('email','scuola@esempio.edu.it',['cv','id'],'Classe A045'))
 def test_pec(self):
    self.assertEqual(contacts('Inoltrare la domanda a MIIC123456@pec.istruzione.it')['method'],'pec')
 def test_portal(self):
    r=contacts('Inviare la candidatura esclusivamente tramite la piattaforma https://esempio.edu.it/form. Email scuola@esempio.it')
    self.assertEqual((r['method'],r['email'],r['form']),('form','','https://esempio.edu.it/form'))
 def test_office(self):
    r=contacts('Per informazioni sulla candidatura MIIC123456@istruzione.it Tel. 02 1234567')
    self.assertEqual((r['officeEmail'],r['email'],r['phone']),('miic123456@istruzione.it','','02 1234567'))
 def test_ambiguous(self):
    self.assertFalse(contacts('Inviare la domanda ad a@test.it oppure b@test.it')['email'])
 def test_mailto(self):
    c=Mock()
    c.get.return_value=(b'<main>Inviare la candidatura a <a href="mailto:test@scuola.edu.it">segreteria</a></main>','https://scuola.edu.it/')
    self.assertEqual(contacts(document_text(c,'https://scuola.edu.it/'))['email'],'test@scuola.edu.it')
 def test_full(self):
    r=qualify(dict(region='Lazio',province='Roma',school='Istituto'), 'https://test.edu.it/a','Interpello A045','Scadenza: 22/12/2099 ore 11:00. Inviare domanda a sede@test.edu.it')
    self.assertEqual(r['email'],'sede@test.edu.it')
 def test_queries(self):
    self.assertEqual(len(set(QUERIES)),30)
    for slot in range(6):self.assertEqual(len(QUERIES[slot::6]),5)
 @patch.dict(os.environ,TAVILY_API_KEY='mock',ENABLE_ONLINE_AI='1')
 @patch('discovery.requests.post')
 @patch('discovery.search')
 def test_discovery(self,search,post):
    post.return_value.json.side_effect=[{'slot':0},{'order':[1,0]},{'slot':None}]
    search.return_value=[{'url':'https://untrusted.com/'},{'url':'https://a.edu.it/'},{'url':'https://b.edu.it/'}]
    self.assertEqual([x['url'] for x in discover('https://example.test','x',[],{})],['https://b.edu.it/','https://a.edu.it/'])
    self.assertEqual(discover('https://example.test','x',[],{}),[])
    self.assertEqual(search.call_count,5)
