import csv, sys, re, unicodedata, io
from urllib.parse import urlsplit

def norm(s):return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().lower())
def run(path,province=''):
    data=open(path,'rb').read()
    try:txt=data.decode('utf-8-sig')
    except UnicodeDecodeError:txt=data.decode('cp1252')
    dialect=csv.Sniffer().sniff(txt[:16000],delimiters=',;\t|')
    records=csv.DictReader(io.StringIO(txt),dialect=dialect); out={}
    for r in records:
        d={norm(k):str(v or '').strip() for k,v in r.items() if k}
        web=d.get('sitowebscuola') or d.get('sitoweb') or d.get('indirizzowebscuola') or '';  reg=d.get('regione',''); prov=d.get('provincia',''); school=d.get('denominazioneistitutoriferimento') or d.get('denominazionescuola','')
        if not web or not reg or not prov or (province and norm(prov)!=norm(province)):continue
        if not re.match(r'^https?://',web,re.I):web='https://'+web
        if web.lower().startswith('http://'):web='https://'+web[7:]
        u=urlsplit(web)
        if not u.hostname or '.' not in u.hostname or u.username or u.password or any(ch.isspace() for ch in web):continue
        out.setdefault(web.rstrip('/'),dict(url=web.rstrip('/'),region=reg.title(),province=prov.title(),school=school,kind='html'))
    if not out:raise SystemExit('Nessuna scuola: controllare intestazioni CSV e provincia')
    with open('schools.csv','w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['url','region','province','school','kind']);w.writeheader();w.writerows(sorted(out.values(),key=lambda x:x['url']))
    print(len(out),'siti distinti importati; non equivale a scuole monitorate con successo')
if __name__=='__main__':run(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else '')
