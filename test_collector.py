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
if __name__=='__main__':unittest.main()
