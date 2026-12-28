import csv, io, os, re, time, socket, ipaddress, hashlib, json, shutil, tempfile, subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, urljoin, urldefrag, urlencode, parse_qs, urlunsplit
from urllib.robotparser import RobotFileParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
import requests

from bs4 import BeautifulSoup
from pypdf import PdfReader
from semantic_ai import AI
from candidature import contacts
from discovery import discover
from territori41 import locate

UA='InterpelloGO/1.0 (public school notices; '+os.getenv('CRAWLER_CONTACT','contact via repository')+')'
ROME=ZoneInfo('Europe/Rome')
CODE=re.compile(r'(?<![A-Za-z0-9])(?:[AB]-?0?\d{2}|[AB][A-Z][0-9][A-Z0-9]|[AB][A-Z][0-9]{2}|AAAA|EEEE|EEIL|EEEM|EEHN|ADAA|ADEE|ADMM|ADSS|AD0J|PPPP)(?![A-Za-z0-9])')
NOTICE=re.compile(r'\binterpell[oi]\b|avviso.{0,80}supplenz',re.I)
EXCLUDE=re.compile(r'\b(?:esit[oi]|informativa privacy|privacy|decreto di (?:assegnazione|individuazione|nomina)|decreto assegnazione|graduatoria definitiva|rettifica graduatoria|annullamento|revoca|nomina avvenuta|assegnazione incarico)\b',re.I)
DISCOVER=re.compile(r'albo(?:\s|[-_])|bacheca|interpell[oi]|amministrazione trasparente|notizie|novità|avvisi',re.I)
GENERIC=re.compile(r'^(?:(?:procedure|avvisi|raccolta|elenco|sezione|portale) (?:di |per )?)?interpell[oi](?:\s*\(ex mad\)| docenti| per supplenze)?$|^https?://|^entra in|raccolta di bandi|^informativa|^avviso importante\s*[-–]',re.I)

# Explicit alternative formulations: semantic suggestions never replace these
# verifiable text signals when accepting a document.
ALT_NOTICE=re.compile(r'(?i)(?:ricerca|reclutament\w*|disponibilit[aà]|manifestazion\w* di interesse|copertura|selezion\w*|conferiment\w*)[^.!?]{0,100}(?:docent\w*|insegnant\w*|supplenz\w*)|(?:docent\w*|insegnant\w*|supplenz\w*)[^.!?]{0,80}(?:ricerca|reclutament\w*|disponibilit[aà]|posti vacanti)')

def candidate_title(title):
    return len(title)>=12 and NOTICE.search(title) and not EXCLUDE.search(title) and not GENERIC.search(title)

def alternate_title(title):
    return len(title)>=12 and bool(ALT_NOTICE.search(title)) and not EXCLUDE.search(title) and not GENERIC.search(title) and not old_title(title)

def notice_evidence(text):
    return bool(NOTICE.search(text) or ALT_NOTICE.search(text))

def eligible_title(title):
    return candidate_title(title) or alternate_title(title)

def semantic_rank(items,kind='notice'):
    if not AI.ready:return items
    # Keep every ordinary candidate; scores affect priority, not truth.
    labels=[label[:700] for _,label in items]
    scores=AI.scores(kind,labels)
    if not scores:return items
    return sorted(items,key=lambda pair: scores.get(pair[1][:700],(0.,-1.))[1],reverse=True)

def candidate_queue(items, ordinary_limit, extra_limit):
    unique={}
    for link,title in items:
        previous=unique.get(link)
        if previous is None or (candidate_title(title) and not candidate_title(previous)):
            unique[link]=title
    ordinary=[]; extra=[]
    for link,title in unique.items():
        if old_title(title):continue
        if candidate_title(title):ordinary.append((link,title))
        elif alternate_title(title):extra.append((link,title))
    # Keep baseline ordering and budget. AI can rank the additional candidates,
    # never displace ordinary candidates already eligible in the baseline.
    return ordinary[:ordinary_limit]+semantic_rank(extra)[:extra_limit]

def discovery_priority(url):
    return (not bool(re.search(r'interpell',url,re.I)),not bool(re.search(r'albo|bacheca',url,re.I)))

def current_year(now=None):
    now=now or datetime.now(ROME)
    return now.year-(now.month<9)

def old_title(title):
    y=current_year(); years=re.findall(r'(?<!\d)(20\d{2})\s*[/–-]\s*(20\d{2}|\d{2})(?!\d)',title)
    return bool(years) and all(int(a)<y for a,b in years)

def public(url):
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443): raise ValueError('URL non HTTPS pubblico')
    for x in socket.getaddrinfo(u.hostname,443):
        if not ipaddress.ip_address(x[4][0]).is_global: raise ValueError('IP non pubblico')
    return urldefrag(url)[0]

class Client:
    # Shared for this process: avoid repeating forbidden robots requests from
    # many different school sources; also pace cross-source requests per origin.
    _robots={}; _robot_errors={}; _last={}; _locks={}; _guard=Lock()
    def __init__(self):
        self.robots=self._robots; self.last=self._last; self.calls=0
    @classmethod
    def origin_lock(cls,root):
        with cls._guard:
            return cls._locks.setdefault(root,Lock())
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
        with self.origin_lock(root):
            if root in self._robot_errors:
                raise ValueError('robots.txt non disponibile (cache del ciclo): '+self._robot_errors[root])
            if root not in self.robots:
                try:
                    raw,_=self.raw(root+'/robots.txt',250000)
                    rp=RobotFileParser(); rp.parse(raw.decode('utf-8','replace').splitlines() if raw else [])
                    self.robots[root]=rp
                except Exception as e:
                    self._robot_errors[root]=str(e)[:160]
                    raise
            rp=self.robots[root]
            if not rp.can_fetch('InterpelloGO',url): raise ValueError('robots.txt non consente')
            delay=rp.crawl_delay('InterpelloGO') or rp.crawl_delay('*') or 1
            if delay>15: raise ValueError('crawl-delay troppo alto per pilot')
            time.sleep(max(0,delay-(time.monotonic()-self.last.get(u.netloc,0))))
            data,final=self.raw(url,maxbytes)
            if urlsplit(final).netloc!=u.netloc: raise ValueError('Redirect verso altro host: configurarlo esplicitamente')
            if data is None: raise ValueError('404')
            return data,final

def clean(s):return ' '.join(s.split())
def codes(s):
    # Match explicit uppercase codes; never normalize ordinary Italian "a 10 giorni".
    found=set(CODE.findall(s))
    for m in re.finditer(r'(?i)\b(?:classe(?: di concorso)?|c\.?d\.?c\.?|codice)\s*[:–-]?\s*([AB])\s*-?\s*(0?\d{2})\b',s):
        found.add(m[1].upper()+m[2].zfill(3))
    return ' '.join(sorted({re.sub(r'^([AB])(\d{2})$',r'\g<1>0\2',m.replace('-','')) for m in found}))

MONTHS={m:i for i,m in enumerate('gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre'.split(),1)}
DATE=r'(?:\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*20\d{2}|\d{1,2}\s+(?:'+ '|'.join(MONTHS)+r')\s+20\d{2})'
HOUR=r'(?:[01]?\d|2[0-3])(?:[:.,][0-5]\d)?'

def _date(s):
    nums=re.findall(r'\d+',s)
    if len(nums)==3: d,mo,y=map(int,nums)
    else: d,y=map(int,nums); mo=next(v for k,v in MONTHS.items() if k in s.lower())
    return datetime(y,mo,d)

def deadline_info(text):
    # Only explicit submission deadline labels; no contract-end dates or protocol dates.
    patterns=[rf'(?i)\b(?:scadenza|termine per (?:la )?(?:presentazione|invio)(?: delle? (?:domande|candidature))?)\s*[:–-]?\s*(?:il |del giorno )?(?P<date>{DATE})(?!\d)(?:\s+(?:(?:alle |ore )(?P<h>{HOUR})|(?P<clock>[01]?\d[:.,][0-5]\d|2[0-3][:.,][0-5]\d))(?![\d/]))?',
              rf'(?i)\bentro\s+(?:e non oltre\s+)?(?:le\s+)?ore\s+(?P<h>{HOUR})\s+(?:del(?:\s+giorno)?|di|il)\s+(?P<date>{DATE})',
              rf'(?i)\bentro\s+(?:e non oltre\s+)?(?:il(?:\s+giorno)?|la data del)\s+(?P<date>{DATE})(?:\s*(?:alle |ore )(?P<h>{HOUR}))?']
    # Ignore unrelated deadlines unless nearby language describes applications, or explicit label.
    values=set()
    for pat in patterns:
        for m in re.finditer(pat,text):
            nearby=text[max(0,m.start()-160):min(len(text),m.end()+80)]
            if not re.match(r'(?i)scadenza|termine per',m.group()) and not re.search(r'(?i)candidatur|domand|disponibilit|istanza|presentazion',nearby):continue
            if re.search(r'(?i)presa di servizio|accettazione', text[max(0,m.start()-35):m.start()]):continue
            try:
                d=_date(m['date']); h=m['h'] or m.groupdict().get('clock'); date=d.date().isoformat()
                if h:
                    parts=re.split(r'[:.,]',h); d=d.replace(hour=int(parts[0]),minute=int(parts[1]) if len(parts)>1 else 0)
                    values.add((date,d.isoformat(timespec='minutes')))
                else:values.add((date,''))
            except (ValueError,StopIteration):pass
    if not values:return '', ''
    dates={d for d,t in values}; times={t for d,t in values if t}
    if len(dates)!=1 or len(times)>1:return '', ''
    return next(iter(dates)),next(iter(times),'')

def deadline(s):return deadline_info(s)[1]

def row(src,url,title,detail='',explicit_codes=''):
    title=clean(title)[:450]; c=codes(title+' '+explicit_codes)
    return dict(id='srv2_'+hashlib.sha256(urldefrag(url)[0].encode()).hexdigest()[:40],title=title,url=urldefrag(url)[0],region=src['region'],province=src['province'],codes=c,description=clean(detail)[:700],deadline='',sourceArea=src['school'],qualityVersion=2)

def qualify(src,url,title,text,explicit_codes='',published=''):
    if old_title(title) or EXCLUDE.search(title):return None
    if not text:return None
    day,exact=deadline_info(text)
    now=datetime.now(ROME)
    if (exact and exact<=now.strftime('%Y-%m-%dT%H:%M')) or (day and day<now.date().isoformat()):return None
    y=current_year(now)
    recent=False
    try:recent=0<=(now.date()-_date(published).date()).days<=30
    except (ValueError,StopIteration,TypeError):pass
    # Without a deadline, keep only current-year preventive notices or recent dated notices.
    current=bool(re.search(rf'(?<!\d){y}\s*[/–-]\s*(?:{y+1}|{str(y+1)[-2:]})\b',title+' '+text[:2500]))
    preventive=bool(re.search(r'(?i)interpell.{0,45}preventiv|preventiv.{0,45}interpell',title+' '+text[:500]))
    if not day and not recent and not (current and preventive):return None
    if len(text)<40 and not day:return None
    src=locate(src,text)
    r=row(src,url,title,'',explicit_codes or codes(title+' '+text))
    r.update(contacts(text))
    r['deadline']=exact; r['deadlineDay']=day
    # Keep only limited structured public metadata, not full PDF or candidate information.
    notes=['Fonte: '+src['school']]
    if r['codes']:notes.append('Classi rilevate: '+r['codes'])
    if exact:notes.append('Scadenza rilevata: '+exact.replace('T',' '))
    elif day:notes.append('Data di scadenza: '+day+' (orario non rilevato)')
    else:notes.append('Scadenza non rilevata: verificare sul sito originale')
    if preventive:notes.append('Interpello preventivo: verificare validità e requisiti')
    r['description']=' · '.join(notes)[:700]
    if len(text)>=300 and r['codes'] and day:
        r['_content_key']=hashlib.sha256(('|'.join((src['region'].casefold(),src['province'].casefold(),r['codes'],day,clean(text).casefold()))).encode()).hexdigest()
    return r

REGIONS = ('Abruzzo','Basilicata','Calabria','Campania','Emilia Romagna','Friuli Venezia Giulia','Lazio','Liguria','Lombardia','Marche','Molise','Piemonte','Puglia','Sardegna','Sicilia','Toscana','Trentino Alto Adige','Umbria',"Valle d'Aosta",'Veneto')
def region_name(value):
    norm=lambda x: re.sub(r"[^a-z]",'',x.lower())
    return next((r for r in REGIONS if norm(r)==norm(value)), '')

def national_detail(raw, url, published=''):
    soup=BeautifulSoup(raw,'html.parser')
    for tag in soup.select('script,style,nav,footer,aside'):tag.decompose()
    h=soup.find('h1')
    if not h:return None,False
    title=clean(h.get_text(' '))
    if not codes(title) or EXCLUDE.search(title):return None,False
    # The detail page exposes school · province · region immediately after the heading.
    after=[]
    for t in h.next_elements:
        if isinstance(t,str) and t.strip() and h not in t.parents:
            part=clean(t)
            if re.search(r'(?i)documenti dell[’\']interpello|^disponibilit[aà]$|^scadenza candidature$',part):break
            after.append(part)
            if len(after)>=18:break
    school=province=region=''
    for i in range(len(after)):
        for j in range(i+1,min(len(after),i+8)+1):
            parts=[clean(x) for x in re.split(r'[·•]', ' '.join(after[i:j]))]
            if len(parts)==3 and all(parts) and region_name(parts[-1]):
                school,province,region=parts[0],parts[1],region_name(parts[-1]);break
        if region:break
    if not region:return None,False
    annotate_links(soup,url)
    text=clean(soup.get_text(' '))
    status={clean(x).upper() for x in soup.stripped_strings}
    if status.intersection({'SCADUTO','REVOCATO','ANNULLATO','CHIUSO','NON ATTIVO','ARCHIVIATO'}):return None,True
    if re.search(r'(?i)\b(?:interpello|avviso) (?:revocato|annullato)\b',text):return None,True
    # Prefer the explicitly labelled deadline, not the dates of the contract or service.
    match=re.search(rf'(?i)scadenza\s+candidature\s*[:–-]?\s*(?P<date>{DATE})(?!\d)(?:\s*(?:ore\s*|alle\s*)?(?P<h>[01]?\d[:.,][0-5]\d|2[0-3][:.,][0-5]\d))?',text)
    if match:
        deadline_text='Scadenza: '+match['date']+(' ore '+match['h'] if match['h'] else '')
        # Only the official deadline is passed to the generic filter to avoid conflicting dates.
        text=deadline_text+' '+('Interpello preventivo ' if re.search(r'(?i)interpello preventivo',text) else '')
    elif 'ATTIVO' not in status:
        return None,True
    # Without a clear deadline, keep the same conservative rules as other sources.
    r=qualify(dict(region=region,province=province,school=school),url,school+' – '+title,text,codes(title),published)
    if r:r.update(contacts(clean(soup.get_text(" "))))
    return r,True

def national_details(soup,url,client):
    links={}; expired_links={}; seen_links=set()
    for a in soup.select('a[href*="nazionale_documenti.php"]'):
        link=urljoin(url,a['href']); u=urlsplit(link); q=parse_qs(u.query)
        if u.scheme!='https' or u.netloc!=urlsplit(url).netloc or not q.get('k') or 'file' in q:continue
        link=urlunsplit((u.scheme,u.netloc,u.path,urlencode({'k':q['k'][0]}),''))
        ctx=''
        for parent in a.parents:
            if parent.name in ('html','body','[document]'):break
            if len(parent.select('a[href*="nazionale_documenti.php"]'))>1:break
            ctx=clean(parent.get_text(' '))
            if len(ctx)>4000:break
        dates=re.findall(DATE,ctx,re.I); pub=dates[0] if dates and re.match(DATE,ctx,re.I) else ''
        day,exact=deadline_info(ctx)
        now=datetime.now(ROME)
        expired=(exact and exact<=now.strftime('%Y-%m-%dT%H:%M')) or (day and day<now.date().isoformat())
        seen_links.add(link)
        if expired:
            expired_links[link]=(2,pub)
            continue
        priority=0 if day or re.search(r'(?i)(?<!non )\battivo\b',ctx) else 1
        links[link]=(priority,pub)
    # If duplicate anchors disagree, prefer checking the non-expired context.
    expired_links={u:v for u,v in expired_links.items() if u not in links}
    if not seen_links:return [],0,0
    urgent=[u for u,v in links.items() if v[0]==0]; rest=[u for u,v in links.items() if v[0]==1]
    # Bounded batches; rotate both queues so older entries do not starve.
    def rotate(items,n):
        if not items:return []
        start=(int(time.time()//1800)*n)%len(items)
        return (items+items)[start:start+min(n,len(items))]
    chosen=rotate(urgent,30)+rotate(rest,40-min(30,len(urgent)))
    # Audit at most two apparently expired cards per cycle to detect bad context.
    audit=rotate(list(expired_links),2)
    chosen+=audit
    rows=[]; recognized=0; audit_recognized=0; audit_active=0
    for link in chosen:
        try:
            raw,final=client.get(link,2_000_000)
            if urlsplit(final).netloc!=urlsplit(url).netloc:continue
            r,known=national_detail(raw,final,(links.get(link) or expired_links[link])[1]);recognized+=int(known)
            if link in expired_links:
                audit_recognized+=int(known)
                audit_active+=int(r is not None)
            if r:rows.append(r)
        except Exception as e:print('scheda nazionale non letta',link,str(e)[:120])
    print(f'Nazionale fallback: {len(seen_links)} schede distinte, {len(links)} candidati, {len(expired_links)} apparentemente scaduti, {len(chosen)} richiesti, {recognized} schede riconosciute, {len(rows)} avvisi; audit scaduti: {audit_recognized}/{len(audit)}, attivi recuperati: {audit_active}')
    return rows,recognized,len(chosen)

def national(src,client):
    y=current_year(); raw,url=client.get(src['url']+'?'+urlencode({'as':f'{y}/{y+1}','stato':'tutti'}),5_000_000); soup=BeautifulSoup(raw,'html.parser'); rows=[]; recognized=0
    for tr in soup.select('tr'):
        cells=tr.find_all('td',recursive=False)
        if len(cells)<6:continue
        a=tr.select_one('a[href*="nazionale_documenti.php"]')
        if a is None and len(cells)>=7:a=cells[-1].find('a',href=True)
        if not a:continue
        link=urljoin(url,a['href']); school,code,detail=[clean(cells[i].get_text(' ')) for i in [3,4,5]]
        if not link.startswith('https://') or not school or not codes(code):continue
        if not re.fullmatch(r'(?i)Abruzzo|Basilicata|Calabria|Campania|Emilia[- ]Romagna|Friuli[- ]Venezia[- ]Giulia|Lazio|Liguria|Lombardia|Marche|Molise|Piemonte|Puglia|Sardegna|Sicilia|Toscana|Trentino[- ]Alto Adige|Umbria|Valle d[’\']Aosta|Veneto',clean(cells[1].get_text(' '))):continue
        recognized+=1
        if EXCLUDE.search(clean(tr.get_text(' '))[:150]):continue
        r=qualify(dict(region=clean(cells[1].get_text(' ')),province=clean(cells[2].get_text(' ')),school=school),link,school+' – '+code,clean(' '.join(c.get_text(' ') for c in cells[5:])),code,clean(cells[0].get_text(' ')))
        if r:rows.append(r)
    # Alternative markup with explicit header labels (rather than assuming indexes).
    if not recognized:
        for table in soup.select('table'):
            headers=[clean(h.get_text(' ')).lower() for h in table.select('thead th') or table.select('tr th')]
            def idx(*names):return next((i for i,h in enumerate(headers) if any(n in h for n in names)),None)
            ri,pi,si,ci,di=idx('regione'),idx('provincia'),idx('scuola','istituto'),idx('classe','cdc','codice'),idx('descrizione','dettaglio','oggetto','sintesi','avviso')
            if None in (ri,pi,si,ci,di):continue
            for tr in table.select('tr'):
                cells=tr.find_all('td',recursive=False); a=tr.select_one('a[href*="nazionale_documenti.php"]')
                if not a or len(cells)<=max(ri,pi,si,ci,di):continue
                vals=[clean(c.get_text(' ')) for c in cells]; recognized+=1
                r=qualify(dict(region=vals[ri],province=vals[pi],school=vals[si]),urljoin(url,a['href']),vals[si]+' – '+vals[ci],clean(tr.get_text(' ')),vals[ci])
                if r:rows.append(r)
    from_table=bool(recognized)
    if not recognized:
        links=soup.select('a[href*="nazionale_documenti.php"]')
        rows,recognized,attempted=national_details(soup,url,client)
        if not recognized:
            raise ValueError(f'Tabella nazionale non riconosciuta: {len(soup.select("tr"))} righe, {len(links)} link documenti; {attempted} schede tentate')
    if from_table and rows:
        for item in [r for r in rows if r.get('method')=='unknown'][:8]:
            if urlsplit(item['url']).netloc!=urlsplit(url).netloc:continue
            try:
                meta=contacts(document_text(client,item['url']))
                if meta['method']!='unknown':item.update(meta)
            except Exception:pass
    return rows[:1200]
def parse_links(raw,url):
    soup=BeautifulSoup(raw,'html.parser'); out=[]; discover=[]; weak=[]; page_labels=[]; page_weak=[]
    for a in soup.select('a[href]'):
        link=urldefrag(urljoin(url,a['href']))[0]; title=clean(a.get_text(' ') or a.get('title',''))
        if not link.startswith('https://') or link==url:continue
        # Filenames commonly use underscores instead of spaces. Keep links unchanged.
        if re.search(r'\.pdf(?:\?|$)',link,re.I):
            title=clean(title.replace('_',' '))
            if len(title)<10 or title.lower() in ('scarica documento','scarica allegato','download pdf'):
                from urllib.parse import unquote
                name=clean(unquote(urlsplit(link).path.split('/')[-1]).replace('_',' ').replace('-',' '))
                if NOTICE.search(name):title=name[:450]
        if EXCLUDE.search(title):continue
        tr=a.find_parent('tr')
        if tr is not None and (len(title)<12 or title.lower() in ('dettaglio','visualizza','documento','scarica')):
            context=clean(tr.get_text(' '))
            if NOTICE.search(context) and not EXCLUDE.search(context): title=context[:450]
        if candidate_title(title) and not old_title(title):out.append((link,title))
        elif DISCOVER.search(title) and (urlsplit(link).netloc==urlsplit(url).netloc or urlsplit(link).hostname in ['nuvola.madisoft.it','www.portaleargo.it','madinterpello.portaleargo.it','web.spaggiari.eu','trasparenza-pa.net']):
            discover.append(link);page_labels.append((link,title+' '+urlsplit(link).path))
        elif AI.ready and urlsplit(link).netloc==urlsplit(url).netloc:
            if alternate_title(title) and len(weak)<80:weak.append((link,title))
            elif len(title)>=8 and len(page_weak)<80 and re.search(r'(?i)personale|docent|reclut|pubblicazion|comunicazion|circolar|servizi|supplenz|lavoro',title+' '+urlsplit(link).path):
                page_weak.append((link,title+' '+urlsplit(link).path))
    if AI.ready:
        # Thresholds are conservative pilot settings, not probabilities.
        scored=AI.scores('notice',[t for _,t in weak])
        extras=[(u,t) for u,t in semantic_rank(weak) if scored.get(t[:700],(0.,0.))[0]>=0.44 and scored.get(t[:700],(0.,0.))[1]>=0.035][:4]
        out+=extras;AI.extras(len(extras))
        page_scores=AI.scores('page',[t for _,t in page_labels+page_weak])
        new_pages=[(u,t) for u,t in page_weak if page_scores.get(t[:700],(0.,0.))[0]>=0.48 and page_scores.get(t[:700],(0.,0.))[1]>=0.06]
        # Keep the explicit routes first, in their original deterministic priority.
        known=list(dict.fromkeys(discover))
        known.sort(key=discovery_priority)
        extra_urls=[u for u,_ in semantic_rank(new_pages,'page') if u not in known]
        discover=known[:3]+list(dict.fromkeys(extra_urls))[:1]
    return list(dict.fromkeys(out)), list(dict.fromkeys(discover))
def pdf_text(raw):
    from itertools import islice
    chunks=[]
    try:
        for page in islice(PdfReader(io.BytesIO(raw)).pages,12):
            try:chunks.append(page.extract_text() or '')
            except Exception:continue
    except Exception:pass
    t=clean(' '.join(chunks))[:45000]
    if len(t)>=60 or os.getenv('ENABLE_OCR')!='1' or not shutil.which('pdftoppm') or not shutil.which('tesseract'):return t
    try:
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'doc.pdf'; path.write_bytes(raw)
            subprocess.run(['pdftoppm','-f','1','-l','2','-r','150','-png',str(path),str(Path(d)/'page')],check=True,timeout=18,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            chunks=[]
            for f in sorted(Path(d).glob('page-*.png')):
                res=subprocess.run(['tesseract',str(f),'stdout','-l','ita'],capture_output=True,timeout=18,check=True)
                chunks.append(res.stdout.decode('utf-8','replace'))
            return clean(' '.join(chunks))[:45000] or t
    except (OSError,subprocess.SubprocessError):return t

def annotate_links(main,final):
    for a in main.select('a[href]'):
        href=a['href']
        if href.lower().startswith('mailto:') and '@' not in a.get_text():
            a.append(' '+href[7:].split('?')[0])
        elif re.search('candid|modulo|form |compila|piattaforma',a.get_text(' '),re.I) and urljoin(final,href).startswith('https://'):
            a.append(' '+urljoin(final,href))

def document_text(client,url):
    raw,final=client.get(url,8_000_000)
    if raw.startswith(b'%PDF-'):
        return pdf_text(raw)
    soup=BeautifulSoup(raw,'html.parser')
    for el in soup.select('script,style,nav,header,footer,aside,form'):el.decompose()
    main=soup.select_one('.entry-content,.wp-block-post-content,article,main,#content') or soup
    annotate_links(main,final)
    t=clean(main.get_text(' '))[:16000]
    publication=soup.select_one('meta[property="article:published_time"], time[datetime]')
    if publication:
        value=publication.get('content') or publication.get('datetime','')
        try:t+=' Pubblicazione avviso: '+datetime.fromisoformat(value.replace('Z','+00:00')).strftime('%d/%m/%Y')
        except ValueError:pass
    # only follow unambiguous linked notice PDFs, not forms or attachments in bulk
    links=[urljoin(final,a['href']) for a in main.select('a[href]') if re.search(r'\.pdf(?:\?|$)',a['href'],re.I) and not re.search(r'modulo|fac.simile|modello|allegato [ab]\b|domanda',a.get_text(' ')+' '+a['href'],re.I)]
    unique=list(dict.fromkeys(links)); primary=[l for l in unique if NOTICE.search(l)]
    for link in (primary[:2] if primary else unique if len(unique)==1 else []):
        try:
            b,_=client.get(link,8_000_000)
            if b.startswith(b'%PDF-'):t+=' '+pdf_text(b)[:16000]
        except Exception as e: print('allegato non letto',link,str(e)[:100])
    return t

def office_documents(client, url, src):
    raw, final = client.get(url, 8_000_000)
    if raw.startswith(b'%PDF-'):
        return [(final, '', pdf_text(raw))]
    soup=BeautifulSoup(raw,'html.parser')
    for el in soup.select('script,style,nav,header,footer,aside,form'):el.decompose()
    main=soup.select_one('.entry-content,.wp-block-post-content,article,main,#content') or soup
    links={}
    for a in main.select('a[href]'):
        link=urldefrag(urljoin(final,a['href']))[0]; label=clean(a.get_text(' '))
        if urlsplit(link).netloc!=urlsplit(final).netloc or not re.search(r'\.pdf(?:\?|$)',link,re.I):continue
        if re.search(r'(?i)manuale|fac.simile|modello|informativa|modulo|istruzioni',label+' '+link):continue
        links.setdefault(link,label)
    result=[]
    for link,label in list(links.items())[:12]:
        try:
            data,actual=client.get(link,8_000_000)
            if data.startswith(b'%PDF-'):result.append((actual,label,pdf_text(data)))
        except Exception as e:print('allegato ufficio non letto',link,str(e)[:100])
    if not links:
        annotate_links(main,final)
        text=clean(main.get_text(' '))[:16000]
        heading=soup.select_one('h1') or main.select_one('h2')
        label=clean(heading.get_text(' ')) if heading else ''
        # Only a self-contained, individually titled notice, not an archive,
        # list of multiple notices or redirect-only notice.
        if eligible_title(label) and not old_title(label) and re.search(r'(?i)docent|supplenz',text):
            if deadline_info(text)[0] and codes(label+' '+text):
                result.append((final,label,text))
    return result

def scan_office(src,client):
    raw,url=client.get(src['url']); found,_=parse_links(raw,url)
    rows=[]; seen=set(); documents=set(); doc_counts={False:0,True:0}
    local=[(u,t) for u,t in found if urlsplit(u).netloc==urlsplit(url).netloc]
    for link,title in candidate_queue(local,8,2):
        if link in seen:continue
        seen.add(link)
        try:items=office_documents(client,link,src)
        except Exception as e:print('avviso ufficio non letto',link,str(e)[:100]);continue
        extra=not candidate_title(title)
        for doc,label,text in items:
            if doc in documents or doc_counts[extra]>=(6 if extra else 24):continue
            documents.add(doc);doc_counts[extra]+=1
            if not notice_evidence(text) or not re.search(r'(?i)docent|supplenz|insegnant|personale ATA|collaborator[ei] scolastic',text):continue
            if EXCLUDE.search(label) or old_title(label) or not deadline_info(text)[0]:continue
            c=codes(label+' '+text)
            if not c and not re.search(r'(?i)personale ATA|infanzia|primaria|sostegno|collaborator[ei] scolastic',text):continue
            name=label if len(label)>8 and label.lower() not in ('download','scarica','documento') else ''
            if not c:
                c=re.search(r'(?i)personale ATA|infanzia|primaria|sostegno|collaborator[ei] scolastic',text)[0]
            headline='Interpello '+c+(' – '+name if name else '')
            r=qualify(src,doc,headline,text,c)
            if r:
                if not candidate_title(title):
                    assessment=AI.document_score(text)
                    # Semantic scores are diagnostic; explicit source evidence decides.
                    AI.accepted()
                rows.append(r)
    print('Ufficio territoriale:',src['school'],len(seen),'articoli,',len(documents),'documenti,',len(rows),'avvisi')
    return rows

def scan(src):
    client=Client()
    if src['kind']=='web':
        url=src['url']
        title=src['heading']
        t=document_text(client,url)
        if notice_evidence(t) and deadline_info(t)[0] and not EXCLUDE.search(title) and not old_title(title) and (codes(t) or re.search(r'(?i)infanzia|primaria|sostegno|personale ATA|supplenz',t)):
            # Use source text for class codes, never a search snippet.
            if len(set(re.findall(r"(?i)scadenza.{0,25}?("+DATE+r")",t)))<=1:
                r=qualify(src,url,'Interpello – '+src['school']+' – '+(codes(t) or 'Supplenza'),t)
                if r:return [r]
        if urlsplit(url).path.lower().endswith('.pdf'):return []
    if src['kind']=='national':return national(src,client)
    if src['kind']=='office':return scan_office(src,client)
    raw,url=client.get(src['url']); found,more=parse_links(raw,url)
    if not AI.ready:more.sort(key=discovery_priority)
    for page in more[:4 if AI.ready else 3]:
        try:
            b,u=client.get(page); f,_=parse_links(b,u); found+=f
        except Exception as e: print('pagina non letta',page,str(e)[:100])
    rows=[]; seen=set()
    # Specific notice links first, avoid spending the entire budget on portals or old links.
    found.sort(key=lambda x: (not bool(codes(x[1])), not bool(re.search(r'(?i)avviso|preventiv|supplenz',x[1]))))
    found=candidate_queue(found,12,4)
    for link,title in found:
        if link in seen:continue
        seen.add(link)
        if not eligible_title(title) or old_title(title):continue
        if re.search(r'/docente/form/inserisci/|/candidatura(?:/|$)',urlsplit(link).path,re.I):continue
        try:t=document_text(client,link)
        except Exception as e:print('documento non letto',link,str(e)[:100]);continue
        if not notice_evidence(t) or not re.search(r'(?i)docent|insegnant|supplenz|candidatur|classe di concorso|reclutament|personale ATA|collaborator[ei] scolastic',t):continue
        extra=not candidate_title(title)
        # For newly discovered alternative formulations, require explicit class
        # and deadline evidence from the original text, and reject negative semantic matches.
        if extra:
            if not codes(title+' '+t) or not deadline_info(t)[0]:continue
            assessment=AI.document_score(t)
            # Do not veto an otherwise qualified notice solely on semantic similarity.
        pub=re.search(r'Pubblicazione avviso: (\d{2}/\d{2}/\d{4})',t)
        r=qualify(src,link,title,t,published=pub[1] if pub else '')
        if r:
            rows.append(r)
            if extra:AI.accepted()
    return rows

def clean_school_sources(schools):
    result={}
    for r in schools:
        try:
            u=urlsplit(r.get('url','')); host=(u.hostname or '').lower()
            if u.scheme!='https' or not host or u.username or u.password or u.port not in (443,None):continue
            if not re.fullmatch(r'[a-z0-9.-]+',host) or '.' not in host or re.search(r'\.(?:it|org|com|net|eu)-www\.',host):continue
            if not r.get('region') or not r.get('province'):continue
            key=(host.removeprefix('www.'),u.path.rstrip('/'),u.query)
            result.setdefault(key,r)
        except (ValueError,TypeError):continue
    return list(result.values())

def deduplicate_content(rows):
    # No semantic-only merging: two different jobs may have almost identical text.
    seen=set(); result=[]
    for r in sorted(rows,key=lambda x:(not bool(x.get('deadline')),x['id'])):
        key=r.pop('_content_key',None)
        if key and key in seen:continue
        if key:seen.add(key)
        result.append(r)
    return result

def regional_batch(schools,n,turn):
    """One rotating province per region, then a size-proportional national pass."""
    groups={}
    for s in schools:
        region=region_name(s['region']) or s['region'].strip()
        groups.setdefault(region,{}).setdefault(s['province'].strip().casefold(),[]).append(s)
    if not groups:return []
    selected={}
    target=min(len(schools),n)
    regions=sorted(groups)
    count=min(target,len(regions))
    for j in range(count):
        step,idx=divmod(turn*count+j,len(regions))
        area=groups[regions[idx]]
        cycle,p=divmod(step,len(area))
        candidates=area[sorted(area)[p]]
        s=candidates[cycle%len(candidates)]
        selected[s['url']]=s
    if len(selected)<target:
        # Keep the second pass independent of region size and CSV ordering.
        pool=sorted(schools,key=lambda s:hashlib.sha256(s['url'].encode()).digest())
        start=turn*(target-count)
        for k in range(len(pool)):
            s=pool[(start+k)%len(pool)]
            selected[s['url']]=s
            if len(selected)>=target:break
    return list(selected.values())

def source_list():
    with open('sources.csv',encoding='utf-8-sig',newline='') as f: base=list(csv.DictReader(f))
    turn=int(os.getenv('GITHUB_RUN_NUMBER') or int(time.time()//1800))
    with open('uffici41.csv',encoding='utf-8-sig',newline='') as f: offices=list(csv.DictReader(f))
    # Limit extra office requests per cycle.
    base.extend(offices[turn%2::2])
    p=Path('schools.csv')
    if p.exists():
        with p.open(encoding='utf-8-sig',newline='') as f: raw=list(csv.DictReader(f))
        schools=clean_school_sources(raw)
        fixed={x['url'].rstrip('/') for x in base}
        schools=[s for s in schools if s['url'].rstrip('/') not in fixed]
        # Retire legacy school domains only if a matching edu.it URL exists.
        modern={urlsplit(s['url']).hostname.removeprefix('www.').removesuffix('.edu.it')
                for s in schools if urlsplit(s['url']).hostname.endswith('.edu.it')}
        def legacy(s):
            host=urlsplit(s['url']).hostname.removeprefix('www.')
            return host.endswith('.gov.it') and host[:-7] in modern and not urlsplit(s['url']).path.strip('/')
        schools=[s for s in schools if not legacy(s)]
        n=max(1,min(60,int(os.getenv('BATCH_SIZE','20'))))
        batch=regional_batch(schools,n,turn)
        print('Anagrafica:',len(raw),'URL in rotazione:',len(schools),'selezionati:',len(batch))
        if not batch:print('ATTENZIONE: nessuna scuola valida nel CSV')
        base.extend(batch)
    else:print('ATTENZIONE: manca schools.csv')
    return list({r['url']:r for r in base}.values())

def main():
    api=os.getenv('SERVER_URL','').rstrip('/'); token=os.getenv('INGEST_TOKEN',''); dry=os.getenv('DRY_RUN')=='1'
    if not dry and (not api.startswith('https://') or not token):raise SystemExit('Configura SERVER_URL e INGEST_TOKEN')
    AI.start()
    sources=source_list(); rows={}; ok=failed=0
    def post(path,body):
        r=requests.post(api+path,json=body,headers={'Authorization':'Bearer '+token},timeout=30,allow_redirects=False)
        if r.status_code!=200:raise ValueError('Worker HTTP '+str(r.status_code))
        return r.json()
    web={}
    if not dry:
        try:
            for url in post('/sources',{}).get('urls',[]):
                if re.fullmatch(r'https://[a-z0-9.-]+\.edu\.it/',url,re.I) and not any(s['url'].rstrip('/')==url.rstrip('/') for s in sources):
                    sources.append(dict(url=url,school=urlsplit(url).hostname,region='',province='',kind='html'))
        except Exception as e:print('Archivio siti non disponibile',type(e).__name__)
    discovered=set()
    if not dry:
        try:
            pages=discover(api,token,sources,web)
            seen={s['url'] for s in sources}
            sources.extend(p for p in pages if p['url'] not in seen)
        except Exception as e:
            web['webErrors']=web.get('webErrors',0)+1
            print('Ricerca web non disponibile',type(e).__name__)
    # Serialize same-host sources; modest concurrency across groups.
    def regions(items):
        return sorted({region_name(s.get('region','')) for s in items} - {''})
    completed=[]; errors={}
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
                if e is not None:
                    failed+=1
                    category=next((k for k,pattern in [('dns','name or service|name resolution|nodename'),('redirect','redirect'),('tls','ssl|certifica'),('403','403 client'),('robots','robots.txt'),('timeout','timed out|timeout')] if re.search(pattern,e,re.I)),'other')
                    errors[category]=errors.get(category,0)+1
                    print('FAIL',s['url'],e[:180]);continue
                completed.append(s)
                ok+=1; print('OK',s['url'],len(rr))
                if rr and s['kind']=='web' and urlsplit(s['url']).hostname.endswith('.edu.it'):
                    discovered.add('https://'+urlsplit(s['url']).hostname+'/')
                for r in rr:
                    prior=rows.get(r['id']);
                    if prior:
                        r['codes']=' '.join(sorted(set(prior['codes'].split()+r['codes'].split())))
                        if prior['deadline'] and not r['deadline']:r['deadline']=prior['deadline'];r['deadlineDay']=prior['deadlineDay']
                        if prior.get('email') and not r.get('email') and r.get('method')!='form':continue
                    rows[r['id']]=r
    values=deduplicate_content(list(rows.values())); stats=dict(ok=ok,failed=failed,rows=len(values),configured=len(sources),qualityVersion=2,withDeadline=sum(bool(r['deadline']) for r in values),withCodes=sum(bool(r['codes']) for r in values),withDeadlineDay=sum(bool(r.get('deadlineDay')) for r in values));stats.update(AI.stats());stats.update(web);stats["contacts"]=sum(bool(r.get("email")) for r in values);stats['duplicatesRemoved']=len(rows)-len(values)
    stats.update(collectorVersion='4.1',regionsPlanned=len(regions(sources)),regionsRead=len(regions(completed)),
        provincesRead=len({(region_name(s.get('region','')),s['province'].casefold()) for s in completed if s.get('province') and region_name(s.get('region',''))}),
        officesRead=sum(s['kind']=='office' for s in completed),failures=errors,
        forms=sum(r.get('method')=='form' for r in values),
        formLinks=sum(bool(r.get('form')) for r in values),
        officeContacts=sum(bool(r.get('officeEmail') or r.get('officePec')) for r in values))
    print('Regioni con fonti lette:',regions(completed))
    print('Regioni senza fonti lette:',sorted(set(REGIONS)-set(regions(completed))))
    print(stats)
    if not ok:raise SystemExit('Nessuna fonte consultata')
    if dry:return
    if discovered:
        try:stats['sitesAddedOrUpdated']=post('/sources',dict(urls=sorted(discovered))).get('accepted',0)
        except Exception as e:print('Salvataggio fonti non disponibile',type(e).__name__)
    for i in range(0,len(values),40):post('/ingest',{'rows':values[i:i+40]})
    post('/complete',{'stats':stats})
    print('Archivio aggiornato, righe inviate:',len(values))
if __name__=='__main__':main()
