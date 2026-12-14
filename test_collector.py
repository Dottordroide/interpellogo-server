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
if __name__=='__main__':unittest.main()
