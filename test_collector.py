import unittest
from collector import parse_links, codes, deadline, row, national

class Test(unittest.TestCase):
 def test_links(self):
  html=b'<a href="/p.pdf">Interpello A-45</a><a href="/esito">Esito interpello</a><a href="/albo">Albo online</a>'
  found,more=parse_links(html,'https://school.example/')
  self.assertEqual(found,[('https://school.example/p.pdf','Interpello A-45')]);self.assertEqual(more,['https://school.example/albo'])
 def test_codes(self):self.assertEqual(codes('A-45 A047 A45 ADEE'),'A045 A047 ADEE')
 def test_deadline(self):
  self.assertEqual(deadline('Scadenza: 20/12/2099 ore 10:30'),'2099-12-20T10:30');self.assertEqual(deadline('inizio 20/12/2099'),'')
 def test_national(self):
  class Mock:
   def get(self,*args):return b'<tr><td>1</td><td>Lombardia</td><td>Milano</td><td>IC Demo</td><td>A-45</td><td>Scadenza: 20/12/2099 10:30</td><td><a href="https://school.example/notice.pdf">PDF</a></td></tr>',args[0]
  r=national({'url':'https://example.org/'},Mock());self.assertEqual(r[0]['codes'],'A045');self.assertEqual(r[0]['province'],'Milano')
 def test_id(self):
  src={'region':'Lombardia','province':'Milano','school':'Demo'}
  self.assertEqual(row(src,'https://example.org/a#x','Interpello A45')['id'],row(src,'https://example.org/a','Interpello A045')['id'])

class QualityTest(unittest.TestCase):
 def setUp(self):
  self.src={'region':'Lombardia','province':'Milano','school':'Demo'}
 def test_no_false_a10(self):
  self.assertEqual(codes('supplenze fino a 10 gg. ADEE A047 AB24 AM2B BA02 PPPP'),'A047 AB24 ADEE AM2B BA02 PPPP')
 def test_deadline_forms(self):
  from collector import deadline_info
  self.assertEqual(deadline_info('Inviare la candidatura entro le ore 9.30 del 20 dicembre 2099'),('2099-12-20','2099-12-20T09:30'))
  self.assertEqual(deadline_info('Scadenza: 20/12/2099'),('2099-12-20',''))
  self.assertEqual(deadline_info('Scadenza: 20/12/2099 18:15'),('2099-12-20','2099-12-20T18:15'))
  self.assertEqual(deadline_info('Supplenza fino al 30/06/2099'),('',''))
 def test_ambiguous_dates(self):
  from collector import deadline_info
  self.assertEqual(deadline_info('Scadenza: 20/12/2099 10:30. Scadenza: 21/12/2099 10:30'),('',''))
 def test_bad_titles(self):
  from collector import candidate_title
  for title in ['INFORMATIVA PRIVACY PER INTERPELLI E M.A.D.','DECRETO ASSEGNAZIONE INCARICO di supplenza a seguito di interpello','Interpelli (ex Mad)','https://example.org/interpelli','ENTRA in MAD Interpello','Raccolta di bandi di gara, interpelli, reclutamento esperti']:
   self.assertFalse(candidate_title(title),title)
 def test_quality(self):
  from collector import qualify,current_year
  y=current_year(); url='https://school.example/notice'
  self.assertIsNone(qualify(self.src,url,'Interpello A045',''))
  self.assertIsNone(qualify(self.src,url,'Interpello A045','Scadenza: 20/12/2020 10:00'))
  self.assertIsNone(qualify(self.src,url,f'Interpello A045 {y-1}/{y}','Scadenza: 20/12/2099 10:00'))
  r=qualify(self.src,url,'Interpello A045','Scadenza: 20/12/2099 10:00')
  self.assertEqual(r['deadline'],'2099-12-20T10:00');self.assertEqual(r['codes'],'A045');self.assertEqual(r['qualityVersion'],2)
 def test_preventive(self):
  from collector import qualify,current_year
  y=current_year(); r=qualify(self.src,'https://school.example/n',f'Interpello preventivo EEEE {y}/{y+1}','Avviso per il reclutamento di docenti per supplenze brevi')
  self.assertIsNotNone(r);self.assertEqual(r['deadline'],'');self.assertIn('verificare',r['description'])
 def test_unreadable_skipped(self):
  from collector import scan
  from unittest.mock import patch
  class C:
   def get(self,url,*args):
    if url.endswith('/notice'):raise ValueError('404')
    return b'<a href="/notice">Interpello A045 docenti</a>',url
  with patch('collector.Client',C):self.assertEqual(scan(dict(self.src,url='https://school.example/',kind='html')),[])
class NationalRegressionTest(unittest.TestCase):
 def test_six_columns(self):
  class Mock:
   def get(self,*args):return b'<table><tr><td>12/12/2026</td><td>Lombardia</td><td>Milano</td><td>IC Demo</td><td>A045</td><td>Scadenza: 20/12/2099 10:30 <a href="nazionale_documenti.php?k=demo">Vai</a></td></tr></table>',args[0]
  r=national({'url':'https://example.org/nazionali.php'},Mock());self.assertEqual(len(r),1);self.assertEqual(r[0]['deadline'],'2099-12-20T10:30');self.assertEqual(r[0]['codes'],'A045')
 def test_unrecognized_markup(self):
  class Mock:
   def get(self,*args):return b'<html><a href="nazionale_documenti.php?k=demo">Vai</a></html>',args[0]
  with self.assertRaisesRegex(ValueError,'0 righe, 1 link documenti'):national({'url':'https://example.org/nazionali.php'},Mock())
 def test_deadline_in_last_cell(self):
  class Mock:
   def get(self,*args):return b'<table><tr><td>12/12/2026</td><td>Lombardia</td><td>Milano</td><td>IC Demo</td><td>A047</td><td>Supplenza</td><td>Scadenza: 20/12/2099 10:30 <a href="nazionale_documenti.php?k=demo">Vai</a></td></tr></table>',args[0]
  r=national({'url':'https://example.org/nazionali.php'},Mock());self.assertEqual(r[0]['deadline'],'2099-12-20T10:30')
class NationalCardTest(unittest.TestCase):
 def detail(self,status='ATTIVO',date='20/12/2099 ore 10:30'):
  return f'<main><h1>A047 – Matematica applicata</h1><p><span>Istituto Demo</span> · <span>Milano</span> · <span>Lombardia</span></p><h2>Documenti dell’interpello</h2><span>{status}</span><div>Disponibilità</div><p>18 ore fino al 30/06/2099</p><div>Scadenza candidature</div><p>{date}</p></main>'.encode()
 def test_card_layout(self):
  from collector import national_detail
  r,known=national_detail(self.detail(),'https://example.org/nazionale_documenti.php?k=demo')
  self.assertTrue(known);self.assertEqual(r['codes'],'A047');self.assertEqual(r['province'],'Milano');self.assertEqual(r['sourceArea'],'Istituto Demo');self.assertEqual(r['deadline'],'2099-12-20T10:30')
 def test_closed_card(self):
  from collector import national_detail
  for status in ('SCADUTO','REVOCATO','NON ATTIVO'):
   self.assertEqual(national_detail(self.detail(status),'https://example.org/nazionale_documenti.php?k=demo'),(None,True))
  self.assertEqual(national_detail(self.detail(date='20/12/2020 ore 10:30'),'https://example.org/nazionale_documenti.php?k=demo'),(None,True))
 def test_fallback_dedup_and_no_pdf(self):
  detail=self.detail()
  class Mock:
   calls=[]
   def get(self,url,*args):
    self.calls.append(url)
    if 'nazionali.php' in url:return b'<div><a href="nazionale_documenti.php?k=demo">Vai</a><a href="nazionale_documenti.php?k=demo">Vai</a><a href="nazionale_documenti.php?file=x.pdf&amp;k=demo">PDF</a></div>',url
    return detail,url
  client=Mock();r=national({'url':'https://example.org/nazionali.php'},client)
  self.assertEqual(len(client.calls),2);self.assertEqual(len(r),1);self.assertEqual(r[0]['region'],'Lombardia')
 def test_unknown_location(self):
  from collector import national_detail
  self.assertEqual(national_detail(b'<h1>A045</h1><p>Scadenza candidature 20/12/2099</p>','https://example.org/nazionale_documenti.php?k=demo'),(None,False))

class OfficeTest(unittest.TestCase):
 def test_split_office_documents(self):
  from collector import scan_office
  from unittest.mock import patch
  class Mock:
   def get(self,url,*args):
    if url.endswith('/list'):return b'<a href="/article">Interpelli personale docente A045 A047</a>',url
    if url.endswith('/article'):return b'<article><a href="/one.pdf">Istituto Uno</a><a href="/two.pdf">Istituto Due</a><a href="/manuale.pdf">Manuale</a></article>',url
    return b'%PDF-'+url.encode(),url
  def text(raw):return 'Avviso interpello supplenza docente '+('A045' if b'one.pdf' in raw else 'A047')+' Scadenza: 20/12/2099 10:30'
  with patch('collector.pdf_text',text):r=scan_office(dict(url='https://office.example/list',region='Lazio',province='Roma',school='UST Roma'),Mock())
  self.assertEqual(len(r),2);self.assertEqual({x['codes'] for x in r},{'A045','A047'})
 def test_umbria_region(self):
  from collector import region_name
  self.assertEqual(region_name('Umbria'),'Umbria')

class FileTitleTest(unittest.TestCase):
 def test_pdf_filename_underscores(self):
  found,_=parse_links(b'<a href="/interpello.pdf">INTERPELLO_A045_2026_2027.pdf</a>', 'https://school.example/')
  self.assertEqual(len(found),1)
  self.assertEqual(codes(found[0][1]),'A045')
 def test_pdf_excluded(self):
  found,_=parse_links(b'<a href="/esito.pdf">ESITO_INTERPELLO_A045.pdf</a>', 'https://school.example/')
  self.assertEqual(found,[])

class OfficeHtmlAndRobotsTest(unittest.TestCase):
 def test_office_html_notice(self):
  from collector import scan_office
  class Mock:
   def get(self,url,*args):
    if url.endswith('/list'):return b'<a href="/article">Interpello personale docente A045</a>',url
    return b'<article><h1>Interpello docente A045</h1><p>Avviso per supplenza docente. Scadenza: 20/12/2099 ore 10:30</p></article>',url
  r=scan_office(dict(url='https://office.example/list',region='Lazio',province='Roma',school='UST Roma'),Mock())
  self.assertEqual(len(r),1);self.assertEqual(r[0]['codes'],'A045');self.assertEqual(r[0]['deadline'],'2099-12-20T10:30')
 def test_office_generic_html_not_notice(self):
  from collector import office_documents
  class Mock:
   def get(self,url,*args):return b'<article><h1>Interpelli</h1><p>Avviso supplenza docente A045 Scadenza: 20/12/2099</p></article>',url
  self.assertEqual(office_documents(Mock(),'https://office.example/list',{}),[])
 def test_robots_error_shared(self):
  from collector import Client
  from unittest.mock import patch
  root='https://blocked-test.example'; calls=[]
  def raw(self,url,maxbytes):
   calls.append(url);raise ValueError('403')
  try:
   with patch('collector.public',side_effect=lambda x:x),patch.object(Client,'raw',raw):
    for suffix in ('/a','/b'):
     with self.assertRaises(ValueError):Client().get(root+suffix)
   self.assertEqual(calls,[root+'/robots.txt'])
  finally:Client._robot_errors.pop(root,None)
 def test_robots_disallow_shared(self):
  from collector import Client
  from unittest.mock import patch
  root='https://deny-test.example'; calls=[]
  def raw(self,url,maxbytes):
   calls.append(url);return b'User-agent: *\nDisallow: /\n',url
  try:
   with patch('collector.public',side_effect=lambda x:x),patch.object(Client,'raw',raw):
    for suffix in ('/a','/b'):
     with self.assertRaisesRegex(ValueError,'robots.txt non consente'):Client().get(root+suffix)
   self.assertEqual(calls,[root+'/robots.txt'])
  finally:Client._robots.pop(root,None)

class SemanticTest(unittest.TestCase):
 def test_ai_adds_alternative_notice(self):
  from unittest.mock import patch
  from collector import parse_links
  class Fake:
   ready=True
   def scores(self,kind,texts):return {t[:700]:(0.85,0.3) for t in texts}
   def extras(self,n):self.n=n
  fake=Fake()
  html='<a href="/standard">Interpello A045</a><a href="/other">Ricerca urgente di insegnanti per supplenze</a><a href="/bad">Esito interpello per supplenze</a><a href="/section">Comunicazioni personale docente</a>'.encode()
  with patch('collector.AI',fake):found,pages=parse_links(html,'https://school.example/')
  self.assertEqual({x[0] for x in found},{'https://school.example/standard','https://school.example/other'})
  self.assertIn('https://school.example/section',pages);self.assertEqual(fake.n,1)
 def test_ai_low_score_preserves_ordinary(self):
  from unittest.mock import patch
  from collector import parse_links
  class Fake:
   ready=True
   def scores(self,kind,texts):return {t[:700]:(0.2,-0.1) for t in texts}
   def extras(self,n):pass
  with patch('collector.AI',Fake()):
   found,_=parse_links(b'<a href="/a">Interpello A045</a><a href="/b">Ricerca urgente di insegnanti per supplenze</a>','https://school.example/')
  self.assertEqual(found,[('https://school.example/a','Interpello A045')])
 def test_model_disabled(self):
  from semantic_ai import SemanticAI
  from unittest.mock import patch
  with patch.dict('os.environ',{'ENABLE_AI':'0'}):
   ai=SemanticAI();ai.start()
  self.assertFalse(ai.ready);self.assertEqual(ai.scores('notice',['test']),{});self.assertEqual(ai.stats()['aiMode'],'disabled')
 def test_mock_inference_cache(self):
  try:import numpy as np
  except ImportError:self.skipTest('NumPy non disponibile; AI opzionale')
  from semantic_ai import SemanticAI
  class Model:
   def encode(self,texts,**kwargs):return np.array([[1.,0.]]*len(texts))
  a=SemanticAI();a.model=Model();a.refs={'notice':np.array([[1.,0.],[1.,0.],[1.,0.],[0.,1.],[0.,1.]])}
  self.assertEqual(a.scores('notice',['test'])['test'],(1.,1.));a.scores('notice',['test'])
  self.assertEqual(a.stats()['aiScored'],1)
 def test_inference_failure_fallback(self):
  from semantic_ai import SemanticAI
  class Model:
   def encode(self,*a,**kw):raise RuntimeError('demo')
  a=SemanticAI();a.model=Model()
  self.assertEqual(a.scores('notice',['test']),{});self.assertFalse(a.ready);self.assertEqual(a.stats()['aiMode'],'fallback')
 def test_clean_school_sources(self):
  from collector import clean_school_sources
  urls=['https://www.example.edu.it/','https://example.edu.it','https://bad.gov.it-www.example.it','https://example.edu.it/news','https://user:pass@example.org','http://example.org','https://x.example:81/']
  rows=[dict(url=u,region='Lazio',province='Roma') for u in urls]
  self.assertEqual([x['url'] for x in clean_school_sources(rows)],[urls[0],urls[3]])
 def test_dedup_content_conservative(self):
  from collector import deduplicate_content
  rows=[dict(id='a',deadline='x',_content_key='same'),dict(id='b',deadline='x',_content_key='same'),dict(id='c',deadline='x',_content_key='other'),dict(id='d',deadline='x')]
  out=deduplicate_content(rows)
  self.assertEqual([r['id'] for r in out],['a','c','d']);self.assertTrue(all('_content_key' not in r for r in out))
 def test_alt_evidence(self):
  from collector import notice_evidence,alternate_title
  self.assertTrue(notice_evidence('Ricerca urgente di insegnanti per supplenze'))
  self.assertFalse(alternate_title('Esito della ricerca di docenti per supplenze'))
  self.assertFalse(notice_evidence('Orario delle lezioni'))

class HybridRegressionTest(unittest.TestCase):
 def test_ai_cannot_displace_baseline(self):
  from collector import candidate_queue
  from unittest.mock import patch
  ordinary=[(f'https://school.example/{i}',f'Interpello A045 avviso {i}') for i in range(10)]
  extra=[('https://school.example/extra','Ricerca urgente di insegnanti per supplenze')]
  with patch('collector.semantic_rank',side_effect=lambda xs:list(reversed(xs))):
   self.assertEqual(candidate_queue(extra+ordinary,8,2),ordinary[:8]+extra)
 def test_expired_index_audit(self):
  class Mock:
   calls=[]
   def get(self,url,*args):
    self.calls.append(url)
    if 'nazionali.php' in url:return b'<main><div>Scadenza: 20/12/2020 <a href="nazionale_documenti.php?k=demo">Vai</a></div></main>',url
    return NationalCardTest().detail(status='SCADUTO',date='20/12/2020 ore 10:30'),url
  client=Mock()
  self.assertEqual(national({'url':'https://example.org/nazionali.php'},client),[])
  self.assertEqual(len(client.calls),2)
 def test_index_date_audit_recovers_active_detail(self):
  class Mock:
   def get(self,url,*args):
    if 'nazionali.php' in url:return b'<main><div>Scadenza: 20/12/2020 <a href="nazionale_documenti.php?k=demo">Vai</a></div></main>',url
    return NationalCardTest().detail(),url
  self.assertEqual(len(national({'url':'https://example.org/nazionali.php'},Mock())),1)
 def test_explicit_pages_keep_priority(self):
  from unittest.mock import patch
  class Fake:
   ready=True
   def scores(self,kind,texts):return {t[:700]:(0.85,0.3) for t in texts}
   def extras(self,n):pass
  html=b'<a href="/servizi">Servizi personale docente</a><a href="/news">Novita e notizie</a><a href="/albo">Albo online</a><a href="/interpelli">Interpelli</a>'
  with patch('collector.AI',Fake()):_,pages=parse_links(html,'https://school.example/')
  self.assertEqual(pages,['https://school.example/interpelli','https://school.example/albo','https://school.example/news','https://school.example/servizi'])

if __name__=='__main__':unittest.main()
