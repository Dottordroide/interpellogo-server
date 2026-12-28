import os, unittest, io, contextlib, csv
from unittest.mock import patch,Mock
import collector as c
from discovery import daily_queries,relevant
from candidature import contacts
from territori41 import locate,PROVINCES

class National(unittest.TestCase):
 def setUp(self):
    self.schools=[dict(region=r,province=r+str(i),school='scuola',kind='html',url=f'https://s{j}-{i}.edu.it/') for j,r in enumerate(c.REGIONS) for i in range(5)]
 def test_regions(self):
    for n in (20,60):
        batch=c.regional_batch(self.schools,n,10)
        self.assertEqual(len({s['url'] for s in batch}),n)
        self.assertEqual(len({s['region'] for s in batch}),20)
 def test_turns(self):
    self.assertEqual(len({s['url'] for k in range(5) for s in c.regional_batch(self.schools,20,k)}),100)
 def test_small(self):
    self.assertEqual(len(c.regional_batch(self.schools[:2],60,1)),2)
    self.assertEqual(c.regional_batch([],60,1),[])
 def test_queries(self):
    for i in range(22):
        day=daily_queries(i)
        self.assertEqual(len(set(day)),30)
        for k in range(6):self.assertEqual(len(day[k::6]),5)
    self.assertEqual({q.split('provincia di ')[1] for i in range(22) for q in daily_queries(i)[20:25]},set(PROVINCES))
 def test_topic(self):
    self.assertFalse(relevant('agenziaentrate.gov.it','Interpello tributario','https://agenziaentrate.gov.it/',{}))
    self.assertFalse(relevant('abc.edu.it','Iscrizioni alunni','https://abc.edu.it/',{}))
    self.assertTrue(relevant('abc.edu.it','Interpello A045','https://abc.edu.it/',{}))
 def test_transfer(self):
    office=dict(region='Sicilia',province='Agrigento',kind='office')
    self.assertEqual(locate(office,'pzic123456@istruzione.it')['province'],'Potenza')
    self.assertFalse(locate(office,'pzic123456@istruzione.it miic123456@istruzione.it')['province'])
 def test_contacts(self):
    self.assertEqual(contacts('Inviare domanda a AGIC123456 @ istruzione. it')['email'],'agic123456@istruzione.it')
    self.assertFalse(contacts('Non inviare la domanda a AGIC123456@istruzione.it')['email'])
    self.assertFalse(contacts('Per informazioni AGIC123456@istruzione.it')['email'])
 def test_filename(self):
    links,_=c.parse_links(b'<a href="/Interpello_A045_supplenza.pdf">PDF</a>','https://abc.edu.it/')
    self.assertEqual(len(links),1)
 def test_offices(self):
    with open('uffici41.csv') as f: rows=list(csv.DictReader(f))
    self.assertEqual(len(set(r['url'] for r in rows)),10)
    for r in rows:self.assertTrue(r['province'] in PROVINCES and c.region_name(r['region']))
 def test_pdf(self):
    bad=Mock();bad.extract_text.side_effect=ValueError()
    good=Mock();good.extract_text.return_value='Scadenza 12/12/2099'
    with patch('collector.PdfReader') as reader,patch.dict(os.environ,ENABLE_OCR='0'):
        reader.return_value.pages=[bad,good]
        self.assertIn('2099',c.pdf_text(b''))
 def test_run(self):
    env=dict(DRY_RUN='0',SERVER_URL='https://test.invalid',INGEST_TOKEN='dummy',ENABLE_AI='0')
    with patch.dict(os.environ,env),patch('collector.source_list',return_value=self.schools),patch('collector.discover',return_value=[]),patch('collector.scan',return_value=[]),patch('collector.requests.post') as post, contextlib.redirect_stdout(io.StringIO()):
        post.return_value.status_code=200
        post.return_value.json.return_value={}
        c.main()
        stats=post.call_args.kwargs['json']['stats']
        self.assertEqual((stats['regionsRead'],stats['configured'],stats['rows']),(20,100,0))
