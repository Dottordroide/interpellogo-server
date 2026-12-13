import csv, io, os, re, time, socket, ipaddress, hashlib, json, shutil, tempfile, subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, urljoin, urldefrag
from urllib.robotparser import RobotFileParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

UA='InterpelloGO/1.0 (public school notices; '+os.getenv('CRAWLER_CONTACT','contact via repository')+')'
ROME=ZoneInfo('Europe/Rome')
CODE=re.compile(r'\b(?:[AB][- ]?0?\d{2}|[A-Z]{2}[0-9][A-Z0-9]|AAAA|EEEE|EEIL|EEEM|ADAA|ADEE|ADMM|ADSS|AD0J)\b',re.I)
NOTICE=re.compile(r'\binterpell[oi]\b|avviso.{0,50}supplenz',re.I)
EXCLUDE=re.compile(r'esit[oi]|graduatoria definitiva|rettifica graduatoria|annullamento|revoca|nomina avvenuta',re.I)
DISCOVER=re.compile(r'albo(?:\s|[-_])|bacheca|interpell[oi]|amministrazione trasparente|notizie|novità',re.I)

def public(url):
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443): raise ValueError('URL non HTTPS pubblico')
    for x in socket.getaddrinfo(u.hostname,443):
        if not ipaddress.ip_address(x[4][0]).is_global: raise ValueError('IP non pubblico')
    return urldefrag(url)[0]

class Client:
    def __init__(self): self.robots={}; self.last={}; self.calls=0
    def raw(self,url,maxbytes):
        for _ in range(4):
            url=public(url); origin=urlsplit(url).netloc
            time.sleep(max(0,1.0-(time.monotonic()-self.last.get(origin,0))))
            self.last[origin]=time.monotonic(); self.calls+=1
            with requests.get(url,headers={'User-Agent':UA},timeout=(7,12),allow_redirects=False,stream=True) as r:
                if r.is_redirect:
                    target=urljoin(url,r.headers['Location'])
                    if urlsplit(target).netloc!=urlsplit(url).netloc: raise ValueError('Redirect altro host: configurare URL finale')
                    url=target; continue
                if r.status_code==404:return None,url
                r.raise_for_status(); data=bytearray()
                for chunk in r.iter_content(16384):
                    data.extend(chunk)
                    if len(data)>maxbytes: raise ValueError('Documento troppo grande')
                return bytes(data),url
        raise ValueError('Troppi redirect')
    def get(self,url,maxbytes=3_000_000):
        url=public(url); u=urlsplit(url); root=f'{u.scheme}://{u.netloc}'
        if root not in self.robots:
            raw,_=self.raw(root+'/robots.txt',250000); rp=RobotFileParser(); rp.parse(raw.decode('utf-8','replace').splitlines() if raw else []); self.robots[root]=rp
        rp=self.robots[root]
        if not rp.can_fetch('InterpelloGO',url): raise ValueError('robots.txt non consente')
        delay=rp.crawl_delay('InterpelloGO') or rp.crawl_delay('*') or 1
        if delay>15: raise ValueError('crawl-delay troppo alto per pilot')
        time.sleep(max(0,delay-(time.monotonic()-self.last.get(u.netloc,0))))
        data,final=self.raw(url,maxbytes)
        # Do not parse content redirected to another origin; discover it explicitly next run instead.
        if urlsplit(final).netloc!=u.netloc: raise ValueError('Redirect verso altro host: configurarlo esplicitamente')
        if data is None: raise ValueError('404')
        return data,final

def clean(s):return ' '.join(s.split())
def codes(s):return ' '.join(sorted({re.sub(r'^([AB])(\d{2})$',r'\g<1>0\2',re.sub(r'[^A-Z0-9]','',m.upper())) for m in CODE.findall(s)}))
def deadline(s):
    # only explicit label with date and time; ambiguous dates left blank
    m=re.search(r'(?i)scadenza\s*[:–-]?\s*(\d{1,2})[/. -](\d{1,2})[/. -](20\d{2})\s+(?:ore\s*)?(\d{1,2})[:.](\d{2})',s)
    if m:
        d,mo,y,h,mi=map(int,m.groups())
        try:return datetime(y,mo,d,h,mi).isoformat(timespec='minutes')
        except ValueError:pass
    return ''
def row(src,url,title,detail='',explicit_codes=''):
    title=clean(title)[:450]; detail=clean(detail)
    c=codes(title+' '+explicit_codes+' '+detail)
    return dict(id='srv_'+hashlib.sha256((urldefrag(url)[0]+'|'+c).encode()).hexdigest()[:40],title=title,url=urldefrag(url)[0],region=src['region'],province=src['province'],codes=c,description=detail[:700],deadline=deadline(detail),sourceArea=src['school'])
def national(src,client):
    now=datetime.now(ROME); y=now.year-(now.month<9)
    raw,url=client.get(src['url']+f'?as={y}%2F{y+1}&stato=tutti',5_000_000); soup=BeautifulSoup(raw,'html.parser'); rows=[]
    for tr in soup.select('tr'):
        cells=tr.find_all('td');
        if len(cells)<7:continue
        a=cells[-1].find('a',href=True)
        if not a:continue
        link=urljoin(url,a['href']); school,code,detail=[clean(cells[i].get_text(' ')) for i in [3,4,5]]
        if not link.startswith('https://'):continue
        r=row(dict(region=clean(cells[1].get_text(' ')),province=clean(cells[2].get_text(' ')),school=school),link,school+' – '+code,detail,code)
        if r['deadline'] and r['deadline']<datetime.now(ROME).strftime('%Y-%m-%dT%H:%M'):continue
        rows.append(r)
    if not rows: raise ValueError('Tabella nazionale non riconosciuta o vuota')
    return rows[:1200]
def parse_links(raw,url):
    soup=BeautifulSoup(raw,'html.parser'); out=[]; discover=[]
    for a in soup.select('a[href]'):
        link=urldefrag(urljoin(url,a['href']))[0]; title=clean(a.get_text(' ') or a.get('title',''))
        if not link.startswith('https://') or link==url:continue
        if EXCLUDE.search(title):continue
        tr=a.find_parent('tr')
        if tr is not None and (len(title)<12 or title.lower() in ('dettaglio','visualizza','documento','scarica')):
            context=clean(tr.get_text(' '))
            if NOTICE.search(context) and not EXCLUDE.search(context): title=context[:450]
        if NOTICE.search(title) and len(title)>=12 and not EXCLUDE.search(title) and not re.fullmatch(r'(?:procedure di |avvisi di )?interpell[oi](?: docenti| per supplenze)?',title,re.I):out.append((link,title))
        elif DISCOVER.search(title) and (urlsplit(link).netloc==urlsplit(url).netloc or urlsplit(link).hostname in ['nuvola.madisoft.it','www.portaleargo.it','madinterpello.portaleargo.it','web.spaggiari.eu','trasparenza-pa.net']):discover.append(link)
    return out, list(dict.fromkeys(discover))
def pdf_text(raw):
    pdf=PdfReader(io.BytesIO(raw)); t=clean(' '.join(p.extract_text() or '' for p in list(pdf.pages)[:6]))[:25000]
    if len(t)>=60 or os.getenv('ENABLE_OCR')!='1' or not shutil.which('pdftoppm') or not shutil.which('tesseract'):return t
    try:
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'doc.pdf'; path.write_bytes(raw)
            subprocess.run(['pdftoppm','-f','1','-l','2','-r','150','-png',str(path),str(Path(d)/'page')],check=True,timeout=18,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            chunks=[]
            for f in sorted(Path(d).glob('page-*.png')):
                res=subprocess.run(['tesseract',str(f),'stdout','-l','ita'],capture_output=True,timeout=18,check=True)
                chunks.append(res.stdout.decode('utf-8','replace'))
            return clean(' '.join(chunks))[:25000]
    except (OSError,subprocess.SubprocessError):return t

def document_text(client,url):
    raw,final=client.get(url,8_000_000)
    if raw.startswith(b'%PDF-'):
        return pdf_text(raw)
    soup=BeautifulSoup(raw,'html.parser')
    for el in soup.select('script,style,nav,header,footer,aside,form'):el.decompose()
    main=soup.select_one('article,main,.entry-content,#content') or soup
    t=clean(main.get_text(' '))[:16000]
    # only follow unambiguous linked notice PDFs, not forms or attachments in bulk
    links=[urljoin(final,a['href']) for a in main.select('a[href]') if re.search(r'\.pdf(?:\?|$)',a['href'],re.I) and NOTICE.search(a.get_text(' ') or a['href']) and not re.search(r'modulo|fac.simile|domanda',a.get_text(' '),re.I)]
    if len(set(links))==1:
        try:
            b,_=client.get(links[0],8_000_000)
            if b.startswith(b'%PDF-'):t+=' '+pdf_text(b)[:16000]
        except Exception:pass
    return t

def scan(src):
    client=Client()
    if src['kind']=='national':return national(src,client)
    raw,url=client.get(src['url']); found,more=parse_links(raw,url)
    for page in more[:2]:
        try:
            b,u=client.get(page); f,_=parse_links(b,u); found+=f
        except Exception as e: print('pagina non letta',page,str(e)[:100])
    rows=[]; seen=set()
    for link,title in found:
        if link in seen or len(seen)>=8:continue
        seen.add(link); t=''
        try:t=document_text(client,link)
        except Exception as e:print('documento non letto',link,str(e)[:100])
        # Do not store full PDF or candidate personal data. Extract only codes/date; no email.
        r=row(src,link,title,'',codes(t));r['deadline']=deadline(t)
        if r['deadline'] and r['deadline']<datetime.now(ROME).strftime('%Y-%m-%dT%H:%M'):continue
        rows.append(r)
    return rows

def source_list():
    with open('sources.csv',encoding='utf-8-sig',newline='') as f: base=list(csv.DictReader(f))
    p=Path('schools.csv')
    if p.exists():
        with p.open(encoding='utf-8-sig',newline='') as f: schools=list(csv.DictReader(f))
        # Rotate modest batches: one batch per scheduled half-hour.
        n=max(1,int(os.getenv('BATCH_SIZE','20'))); n=min(n,60)
        if schools:
            start=(int(time.time()//1800)*n)%len(schools); base+=(schools+schools)[start:start+min(n,len(schools))]
    return list({r['url']:r for r in base}.values())

def main():
    api=os.getenv('SERVER_URL','').rstrip('/'); token=os.getenv('INGEST_TOKEN',''); dry=os.getenv('DRY_RUN')=='1'
    if not dry and (not api.startswith('https://') or not token):raise SystemExit('Configura SERVER_URL e INGEST_TOKEN')
    sources=source_list(); rows={}; ok=failed=0
    # Serialize same-host sources; modest concurrency across groups.
    groups={}
    for s in sources:groups.setdefault(urlsplit(s['url']).netloc,[]).append(s)
    def group(items):
        out=[]
        for s in items:
            try:out.append((s,scan(s),None))
            except Exception as e:out.append((s,[],str(e)))
        return out
    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(group,groups.values()):
            for s,rr,e in result:
                if e:failed+=1; print('FAIL',s['url'],e[:180]);continue
                ok+=1; print('OK',s['url'],len(rr));rows.update({r['id']:r for r in rr})
    values=list(rows.values()); stats=dict(ok=ok,failed=failed,rows=len(values),configured=len(sources));print(stats)
    if not ok:raise SystemExit('Nessuna fonte consultata')
    if dry:return
    def post(path,body):
        r=requests.post(api+path,json=body,headers={'Authorization':'Bearer '+token},timeout=30);r.raise_for_status()
    for i in range(0,len(values),40):post('/ingest',{'rows':values[i:i+40]})
    post('/complete',{'stats':stats})
if __name__=='__main__':main()
