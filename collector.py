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
from coverage42 import Health, error_kind, key as source_key
from net42 import redirect_allowed, https_candidate, legacy_stem
from improvements43 import AUDIT, challenge_page, archive_next, replace_aliases
from improvements44 import alternate_sources, origin_family, portal_index_url, portal_document_url, js_shell

UA='InterpelloGO/4.4 (public school notices; '+os.getenv('CRAWLER_CONTACT','contact via repository')+')'
ROME=ZoneInfo('Europe/Rome')
CODE=re.compile(r'(?<![A-Za-z0-9])(?:[AB]-?0?\d{2}|[AB][A-Z][0-9][A-Z0-9]|[AB][A-Z][0-9]{2}|AAAA|EEEE|EEIL|EEEM|EEHN|ADAA|ADEE|ADMM|ADSS|AD0J|PPPP)(?![A-Za-z0-9])')
NOTICE=re.compile(r'\binterpell[oi]\b|avviso.{0,80}supplenz',re.I)
EXCLUDE=re.compile(r'\b(?:esit[oi]|informativa privacy|privacy|decreto di (?:assegnazione|individuazione|nomina)|decreto assegnazione|graduatoria definitiva|rettifica graduatoria|annullamento|revoca|nomina avvenuta|assegnazione incarico)\b',re.I)
DISCOVER=re.compile(r'albo(?:\s|[-_])|bacheca|interpell[oi]|amministrazione trasparente|notizie|novità|avvisi',re.I)
GENERIC=re.compile(r'^(?:(?:procedure|avvisi|raccolta|elenco|sezione|portale) (?:di |per )?)?interpell[oi](?:\s*\(ex mad\)| docenti| per supplenze)?$|^https?://|^entra in|raccolta di bandi|^informativa|^avviso importante\s*[-–]',re.I)

# Explicit alternative formulations: semantic suggestions never replace these
# verifiable text signals when accepting a document.
ALT_NOTICE=re.compile(r'(?i)(?:ricerca|reclutament\w*|disponibilit[aà]|manifestazion\w* di interesse|copertura|selezion\w*|conferiment\w*)[^.!?]{0,100}(?:docent\w*|insegnant\w*|supplenz\w*|personale ATA|assistente amministrativo|assistente tecnico|collaborator[ei] scolastic[oi])|(?:docent\w*|insegnant\w*|supplenz\w*|personale ATA|assistente amministrativo|assistente tecnico|collaborator[ei] scolastic[oi])[^.!?]{0,80}(?:ricerca|reclutament\w*|disponibilit[aà]|posti vacanti)')

def candidate_title(title):
    return bool(len(title)>=12 and NOTICE.search(title) and not EXCLUDE.search(title) and not GENERIC.search(title))

def alternate_title(title):
    return len(title)>=12 and bool(ALT_NOTICE.search(title)) and not EXCLUDE.search(title) and not GENERIC.search(title) and not old_title(title)

ROLE_EVIDENCE=re.compile(r'(?i)personale ATA|assistente (?:amministrativo|tecnico)|collaborator[ei] scolastic|scuola (?:primaria|infanzia)|posto (?:comune|sostegno)')

def evidence_role(text):
    return bool(codes(text) or ROLE_EVIDENCE.search(text))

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
    if not re.fullmatch(r'[a-zA-Z0-9.-]+',u.hostname) or len(url)>2500:raise ValueError('Host non valido')
    for x in socket.getaddrinfo(u.hostname,443):
        if not ipaddress.ip_address(x[4][0]).is_global: raise ValueError('IP non pubblico')
    return urldefrag(url)[0]

class Client:
    # Shared for this process: avoid repeating forbidden robots requests from
    # many different school sources; also pace cross-source requests per origin.
    _robots={}; _robot_errors={}; _last={}; _locks={}; _raw_locks={}; _canonical={}; _guard=Lock()
    def __init__(self):
        self.robots=self._robots; self.last=self._last; self.calls=0
    @classmethod
    def origin_lock(cls,root):
        with cls._guard:
            return cls._locks.setdefault(root,Lock())
    @classmethod
    def raw_lock(cls,root):
        with cls._guard:return cls._raw_locks.setdefault(root,Lock())
    def raw(self,url,maxbytes):
        url=public(url)
        with self.raw_lock(urlsplit(url).netloc):
            return self._raw_locked(url,maxbytes)
    def _raw_locked(self,url,maxbytes):
        # One HTTP transaction: redirect is returned to the caller BEFORE following.
        url=public(url); origin=urlsplit(url).netloc
        time.sleep(max(0,1.0-(time.monotonic()-self.last.get(origin,0))))
        self.last[origin]=time.monotonic(); self.calls+=1
        with requests.get(url,headers={'User-Agent':UA},timeout=(7,12),allow_redirects=False,stream=True) as r:
            if r.is_redirect:return None,urljoin(url,r.headers['Location'])
            if r.status_code==404:return None,url
            r.raise_for_status(); data=bytearray()
            for chunk in r.iter_content(16384):
                data.extend(chunk)
                if len(data)>maxbytes:raise ValueError('Documento troppo grande')
            return bytes(data),url
    def _robots_for(self,root):
        # The target origin has its own policy; do not assume permission based on the old site.
        if root in self._robot_errors:
            raise ValueError('robots.txt non disponibile (cache del ciclo): '+self._robot_errors[root])
        if root not in self.robots:
            try:
                raw,final=self.raw(root+'/robots.txt',250000)
                seen={root+'/robots.txt'}; previous=root+'/robots.txt'
                for _ in range(3):
                    if final==previous:break
                    if final in seen or not redirect_allowed(previous,final) or urlsplit(final).path!='/robots.txt':
                        raise ValueError('redirect robots.txt non autorizzato')
                    seen.add(final);previous=public(final)
                    raw,final=self.raw(previous,250000)
                if final!=previous:raise ValueError('redirect robots.txt multiplo')
                if challenge_page(raw):raise ValueError('Pagina di verifica (challenge page) su robots.txt')
                rp=RobotFileParser();rp.parse(raw.decode('utf-8','replace').splitlines() if raw else [])
                self.robots[root]=rp
            except Exception as e:
                self._robot_errors[root]=str(e)[:160]
                raise
        return self.robots[root]
    def get(self,url,maxbytes=3_000_000):
        url=public(https_candidate(url)); initial=url; visited=set()
        for _ in range(5):
            if url in visited:raise ValueError('Ciclo redirect')
            visited.add(url)
            u=urlsplit(url);root=f'{u.scheme}://{u.netloc}'
            with self.origin_lock(root):
                rp=self._robots_for(root)
                if not rp.can_fetch('InterpelloGO',url):raise ValueError('robots.txt non consente')
                delay=rp.crawl_delay('InterpelloGO') or rp.crawl_delay('*') or 1
                rate=rp.request_rate('InterpelloGO') or rp.request_rate('*')
                if rate and rate.requests:delay=max(delay,rate.seconds/rate.requests)
                if delay>15:raise ValueError('crawl-delay troppo alto per pilot')
                time.sleep(max(0,delay-(time.monotonic()-self.last.get(u.netloc,0))))
                data,final=self.raw(url,maxbytes)
            if final!=url:
                if not redirect_allowed(url,final):raise ValueError('Redirect altro host non autorizzato')
                url=public(final);continue
            if data is None:raise ValueError('404')
            if challenge_page(data):raise ValueError('Pagina di verifica (challenge page), accesso automatizzato non disponibile')
            if url!=initial:
                with self._guard:self._canonical[initial]=url
            return data,url
        raise ValueError('Troppi redirect')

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
    patterns=[rf'(?i)\b(?:scadenza(?: (?:delle? )?(?:candidature|domande|istanze|interpello))?|scad\.|termine per (?:la )?(?:presentazione|invio)(?: delle? (?:domande|candidature))?)\s*[:–-]?\s*(?:il |del giorno )?(?P<date>{DATE})(?!\d)(?:\s+(?:(?:alle |ore )(?P<h>{HOUR})|(?P<clock>[01]?\d[:.,][0-5]\d|2[0-3][:.,][0-5]\d))(?![\d/]))?',
              rf'(?i)\bscadenza(?: (?:interpello|candidature|domande|istanze))?\s*[:–-]?\s*(?:alle |ore )(?P<h>{HOUR})\s+(?:del(?:\s+giorno)?|di|il)\s+(?P<date>{DATE})',
              rf'(?i)\bentro\s+(?:e non oltre\s+)?(?:le\s+)?ore\s+(?P<h>{HOUR})\s+(?:del(?:\s+giorno)?|di|il)\s+(?P<date>{DATE})',
              rf'(?i)\bentro\s+(?:e non oltre\s+)?(?:il(?:\s+giorno)?|la data del)\s+(?P<date>{DATE})(?:\s*(?:alle |ore )(?P<h>{HOUR}))?']
    # Ignore unrelated deadlines unless nearby language describes applications, or explicit label.
    values=set()
    for pat in patterns:
        for m in re.finditer(pat,text):
            nearby=text[max(0,m.start()-160):min(len(text),m.end()+80)]
            if not re.match(r'(?i)scadenza|scad\.|termine per',m.group()) and not re.search(r'(?i)candidatur|domand|disponibilit|istanza|presentazion',nearby):continue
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
    src=locate(src,title+' '+text)
    src=dict(src,region=region_name(src.get('region','')))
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
    norm=lambda x: re.sub(r"[^a-z]",'',str(x or '').lower())
    value=norm(value)
    aliases={'valledaostavalledaoste':"Valle d'Aosta",'trentinoaltoadigesdtirol':'Trentino Alto Adige','trentinoaltoadigeautonomo':'Trentino Alto Adige'}
    if value in aliases:return aliases[value]
    return next((r for r in REGIONS if norm(r)==value), '')

NATIONAL_ROLE=re.compile(r'(?i)personale ATA|assistente (?:amministrativo|tecnico)|collaborator[ei] scolastic|scuola (?:primaria|infanzia)|sostegno')
def national_detail(raw, url, published=''):
    if challenge_page(raw):raise ValueError('Pagina di verifica (challenge page)')
    soup=BeautifulSoup(raw,'html.parser')
    for tag in soup.select('script,style,nav,footer,aside'):tag.decompose()
    h=soup.find('h1')
    if not h:return None,False
    title=clean(h.get_text(' '))
    if not (codes(title) or NATIONAL_ROLE.search(title)) or EXCLUDE.search(title):return None,False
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
    rows=[]; recognized=0; audit_recognized=0; audit_active=0; attempted=0
    for link in chosen:
        attempted+=1
        try:
            raw,final=client.get(link,2_000_000)
            if urlsplit(final).netloc!=urlsplit(url).netloc:continue
            r,known=national_detail(raw,final,(links.get(link) or expired_links[link])[1]);recognized+=int(known)
            if link in expired_links:
                audit_recognized+=int(known)
                audit_active+=int(r is not None)
            if r:rows.append(r)
        except Exception as e:
            print('scheda nazionale non letta',link,str(e)[:120]); AUDIT.add('nationalDetailErrors')
            if error_kind(str(e)) in ('challenge','403','429','robots'):
                if not recognized:raise
                break
    print(f'Nazionale fallback: {len(seen_links)} schede distinte, {len(links)} candidati, {len(expired_links)} apparentemente scaduti, {attempted} richiesti, {recognized} schede riconosciute, {len(rows)} avvisi; audit scaduti: {audit_recognized}/{len(audit)}, attivi recuperati: {audit_active}')
    return rows,recognized,attempted

def national(src,client):
    y=current_year(); u=urlsplit(src['url'])
    query=dict(parse_qs(u.query));query.update({'as':[f'{y}/{y+1}'],'stato':['tutti']})
    request=urlunsplit((u.scheme,u.netloc,u.path,urlencode(query,doseq=True),''))
    try:raw,url=client.get(request,5_000_000)
    except Exception as e:
        AUDIT.add('nationalChallenge' if error_kind(str(e))=='challenge' else 'nationalFetchErrors')
        raise
    if challenge_page(raw):
        AUDIT.add('nationalChallenge')
        raise ValueError('Pagina di verifica (challenge page), portale nazionale non letto')
    soup=BeautifulSoup(raw,'html.parser'); rows={}; recognized=0; check={}
    def map_labels(labels):
        def idx(*names):return next((i for i,h in enumerate(labels) if any(n in h for n in names)),None)
        return (idx('data','pubblicazione'),idx('regione'),idx('provincia'),idx('scuola','istituto','ufficio'),idx('classe','cdc','codice','posto'),idx('interpello','descrizione','dettaglio','oggetto','sintesi','avviso'))
    for tr in soup.select('tr, [role="row"]'):
        cells=tr.find_all('td',recursive=False) or tr.select('[role="cell"]')
        if len(cells)<5:continue
        parent=tr.find_parent('table') or tr.find_parent(attrs={'role':'table'})
        headers=[clean(h.get_text(' ')).lower() for h in parent.select('thead th, [role="columnheader"]')] if parent else []
        if not headers and parent:
            first=parent.select_one('tr')
            headers=[clean(h.get_text(' ')).lower() for h in first.select('th')] if first else []
        labels=[clean(str(c.get('data-label') or c.get('aria-label') or '')).lower() for c in cells]
        indices=map_labels(labels if any(labels) else headers)
        if None in indices[1:5]:
            if len(cells)<6:continue
            indices=(0,1,2,3,4,5)
        pubi,ri,pi,si,ci,di=indices
        if max(ri,pi,si,ci)>=len(cells):continue
        vals=[clean(c.get_text(' ')) for c in cells]
        region=region_name(vals[ri].replace('’',"'"));province=vals[pi];school=vals[si];code=vals[ci]
        if not region or not school or not (codes(code) or NATIONAL_ROLE.search(code)):continue
        a=tr.select_one('a[href*="nazionale_documenti.php"]')
        if a is None:a=cells[-1].find('a',href=True)
        if not a:continue
        link=urldefrag(urljoin(url,a['href']))[0]
        if not link.startswith('https://'):continue
        # Direct linked notices may be external official PDFs. Never fetch
        # external detail cards, and don't use arbitrary links as details.
        if urlsplit(link).netloc!=urlsplit(url).netloc and not re.search(r'\.pdf(?:\?|$)',link,re.I):continue
        recognized+=1
        context=clean(tr.get_text(' '))
        statuses={clean(t).upper() for t in tr.stripped_strings}
        if statuses.intersection({'SCADUTO','CHIUSO','NON ATTIVO','REVOCATO','ANNULLATO','ARCHIVIATO'}) or EXCLUDE.search(context[:150]):continue
        published=vals[pubi] if pubi is not None and pubi<len(vals) else ''
        detail=' '.join(v for i,v in enumerate(vals) if i not in (pubi,ri,pi,si,ci))
        day,exact=deadline_info(detail)
        # Publication and contract dates are not deadlines.
        r=qualify(dict(region=region,province=province,school=school),link,school+' – '+code,detail,code,published) if day else None
        if r:rows[link]=r
        if urlsplit(link).netloc==urlsplit(url).netloc and 'nazionale_documenti.php' in urlsplit(link).path and (not day or r):
            # Explicit future deadlines first, then unknown but potentially active.
            check[link]=(0 if 'ATTIVO' in statuses else 1 if r else 2,published)
    AUDIT.add('nationalTableRows',recognized)
    if not recognized:
        links=soup.select('a[href*="nazionale_documenti.php"]')
        if not links:
            page=clean(soup.get_text(' '))
            # Only explicit institutional zero results, not a generic blank/error page.
            empty=re.search(r'(?i)\bnessun(?:[oa])?\s+(?:interpello|risultato|pubblicazione)\b(?:\s+(?:disponibile|trovat[oa]|presente))?|\b(?:interpelli|risultati|pubblicazioni)\s*[:=]\s*0\b|\b0\s+pubblicazioni\b',page)
            if empty:
                AUDIT.add('nationalExplicitEmpty')
                return []
        recovered,known,attempted=national_details(soup,url,client)
        AUDIT.add('nationalDetailsAttempted',attempted);AUDIT.add('nationalDetailsRecognized',known)
        if not known:
            AUDIT.add('nationalUnknownMarkup')
            raise ValueError(f'Tabella nazionale non riconosciuta: {len(soup.select("tr"))} righe, {len(links)} link documenti; {attempted} schede tentate')
        AUDIT.add('nationalRows',len(recovered))
        return recovered
    # Audit at most 32 individual pages: recover deadlines absent from indexes
    # and remove explicit closed notices. Rotate each priority bucket.
    chosen=[]
    for priority,budget in ((0,16),(1,8),(2,8)):
        group=[link for link,v in check.items() if v[0]==priority]
        if not group:continue
        start=int(time.time()//1800)*budget%len(group)
        chosen.extend((group+group)[start:start+min(budget,len(group))])
    for link in chosen:
        AUDIT.add('nationalDetailsAttempted')
        try:
            raw,actual=client.get(link,2_000_000)
            if urlsplit(actual).netloc!=urlsplit(url).netloc:continue
            r,known=national_detail(raw,actual,check[link][1])
            if known:
                AUDIT.add('nationalDetailsRecognized')
                if r:
                    rows.pop(link,None);rows[actual]=r
                else:rows.pop(link,None)
        except Exception as e:
            AUDIT.add('nationalDetailErrors')
            print('scheda nazionale non letta',link,str(e)[:120])
            if error_kind(str(e)) in ('challenge','403','429','robots'):break
    AUDIT.add('nationalRows',len(rows))
    return list(rows.values())[:1200]
def parse_links(raw,url):
    soup=BeautifulSoup(raw,'html.parser'); out=[]; discover=[]; weak=[]; page_labels=[]; page_weak=[]
    if b'javascript' in raw.lower() and js_shell(url,clean(soup.get_text(' ')),bool(soup.select('a[href]'))):
        AUDIT.add('jsShellPages')
        raise ValueError('Archivio richiede JavaScript')
    for a in soup.select('a[href]'):
        link=urldefrag(https_candidate(urljoin(url,a['href'])))[0]; title=clean(a.get_text(' ') or a.get('title','')).replace('_',' ')
        if not link.startswith('https://') or link==url:continue
        if re.search(r'/docente/form/inserisci/|/candidatura(?:/|$)',urlsplit(link).path,re.I):continue
        # Filenames commonly use underscores instead of spaces. Keep links unchanged.
        if re.search(r'\.pdf(?:\?|$)',link,re.I):
            title=clean(title.replace('_',' '))
            if not eligible_title(title):
                from urllib.parse import unquote
                name=clean(unquote(urlsplit(link).path.split('/')[-1]).replace('_',' ').replace('-',' '))
                if NOTICE.search(name) or alternate_title(name):title=name[:450]
        if EXCLUDE.search(title):continue
        tr=a.find_parent('tr')
        if tr is not None and (len(title)<12 or title.lower() in ('dettaglio','visualizza','documento','scarica')):
            context=clean(tr.get_text(' '))
            if notice_evidence(context) and not EXCLUDE.search(context): title=context[:450]
        # Recover an article title next to a generic button; never infer a
        # notice from the whole archive or from an unrelated card.
        if len(title)<12 or title.lower() in ('leggi di più','leggi tutto','visualizza','dettaglio','scarica documento','scopri di più'):
            card=a.find_parent(['article','li'])
            if card is not None:
                heading=card.find(['h2','h3','h4'])
                context=clean(heading.get_text(' ')) if heading else ''
                if eligible_title(context) and not old_title(context):title=context[:450]
        if candidate_title(title) and not old_title(title):out.append((link,title))
        elif alternate_title(title) and urlsplit(link).netloc==urlsplit(url).netloc:
            if not AI.ready:out.append((link,title))
            elif len(weak)<80:weak.append((link,title))
        elif DISCOVER.search(title) and (urlsplit(link).netloc==urlsplit(url).netloc or urlsplit(link).hostname in ['nuvola.madisoft.it','www.portaleargo.it','madinterpello.portaleargo.it','web.spaggiari.eu','trasparenza-pa.net']):
            discover.append(link);page_labels.append((link,title+' '+urlsplit(link).path))
        elif AI.ready and urlsplit(link).netloc==urlsplit(url).netloc:
            if len(title)>=8 and len(page_weak)<80 and re.search(r'(?i)personale|docent|reclut|pubblicazion|comunicazion|circolar|servizi|supplenz|lavoro',title+' '+urlsplit(link).path):
                page_weak.append((link,title+' '+urlsplit(link).path))
    if AI.ready:
        # Thresholds are conservative pilot settings, not probabilities.
        scored=AI.scores('notice',[t for _,t in weak])
        ranked=semantic_rank(weak)
        semantic=[(u,t) for u,t in ranked if scored.get(t[:700],(0.,0.))[0]>=0.44 and scored.get(t[:700],(0.,0.))[1]>=0.035]
        strong=[(u,t) for u,t in ranked if evidence_role(t) and (u,t) not in semantic]
        # At most four, with strong evidence rescued even when the score is low.
        extras=list(dict.fromkeys(strong[:2]+semantic+strong[2:]))[:4]
        if not AI.ready:extras=ranked[:4]
        AUDIT.add('aiWeakTitleCandidates',len(weak));AUDIT.add('aiStrongTitleRescued',sum(p in strong for p in extras))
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
    links=[https_candidate(urljoin(final,a['href'])) for a in main.select('a[href]') if re.search(r'\.pdf(?:\?|$)',a['href'],re.I) and not re.search(r'modulo|fac.simile|modello|allegato [ab]\b|domanda',a.get_text(' ')+' '+a['href'],re.I)]
    unique=list(dict.fromkeys(links)); primary=[l for l in unique if NOTICE.search(l)]
    for link in (primary[:2] if primary else unique if len(unique)==1 else []):
        try:
            b,_=client.get(link,8_000_000)
            if b.startswith(b'%PDF-'):t+=' '+pdf_text(b)[:16000]
        except Exception as e: print('allegato non letto',link,str(e)[:100])
    return t

def office_documents(client, url, src, budget=None):
    raw, final = client.get(url, 8_000_000)
    if raw.startswith(b'%PDF-'):
        return [(final, '', pdf_text(raw))]
    soup=BeautifulSoup(raw,'html.parser')
    for el in soup.select('script,style,nav,header,footer,aside,form'):el.decompose()
    main=soup.select_one('.entry-content,.wp-block-post-content,article,main,#content') or soup
    links={}
    for a in main.select('a[href]'):
        link=urldefrag(https_candidate(urljoin(final,a['href'])))[0]; label=clean(a.get_text(' '))
        if not re.search(r'\.pdf(?:\?|$)',link,re.I):continue
        if urlsplit(link).netloc!=urlsplit(final).netloc and not (urlsplit(link).hostname or '').endswith(('.edu.it','.gov.it')):continue
        if re.search(r'(?i)manuale|fac.simile|modello|informativa|modulo|istruzioni',label+' '+link):continue
        links.setdefault(link,label)
    result=[]
    for link,label in list(links.items())[:12]:
        if budget is not None:
            if budget[0]<=0:break
            budget[0]-=1
        try:
            data,actual=client.get(link,8_000_000)
            if data.startswith(b'%PDF-'):result.append((actual,label,pdf_text(data)))
        except Exception as e:print('allegato ufficio non letto',link,str(e)[:100])
    if not result:
        annotate_links(main,final)
        text=clean(main.get_text(' '))[:16000]
        heading=soup.select_one('h1') or main.select_one('h2')
        label=clean(heading.get_text(' ')) if heading else ''
        # Only a self-contained, individually titled notice, not an archive,
        # list of multiple notices or redirect-only notice.
        if eligible_title(label) and not old_title(label) and notice_evidence(text) and re.search(r'(?i)docent|supplenz|personale ATA|assistente (?:amministrativo|tecnico)|collaborator[ei] scolastic',text):
            if deadline_info(text)[0] and evidence_role(label+' '+text):
                result.append((final,label,text))
    return result

def office_index_links(raw,url):
    # Some territorial lists label links only by class of competition and school.
    # This is a candidate queue, never evidence of a valid notice by itself.
    if not re.search(r'interpell|reclut|assunzion|nomine|albo|supplenz',urlsplit(url).path,re.I):return []
    soup=BeautifulSoup(raw,'html.parser'); result=[]
    main=soup.select_one('.entry-content,.wp-block-post-content,article,main,#content') or soup
    for a in main.select('a[href]'):
        link=urldefrag(https_candidate(urljoin(url,a['href'])))[0]
        if not link.startswith('https://') or link==url:continue
        if not (urlsplit(link).netloc==urlsplit(url).netloc or (urlsplit(link).hostname or '').endswith(('.edu.it','.gov.it'))):continue
        label=clean(a.get_text(' ')).replace('_',' ')
        tr=a.find_parent('tr')
        context=clean(tr.get_text(' ')) if tr else label
        if len(context)<8 or EXCLUDE.search(context) or old_title(context):continue
        if re.search(r'(?i)modulo|fac.simile|modello|graduatori|regolamento|candidatura(?:/|$)',label+' '+urlsplit(link).path):continue
        if not codes(context) and not re.search(r'(?i)personale ATA|assistente amministrativo|collaborator[ei] scolastic|scuola primaria|scuola infanzia',context):continue
        result.append((link,'Interpello '+context[:400]))
    return list(dict.fromkeys(result))[:40]

def scan_office(src,client):
    raw,url=client.get(src['url']); found,_=parse_links(raw,url)
    found+=office_index_links(raw,url)
    deeper=[]
    # Explore at most two explicitly linked pages in the same archive.
    seen_pages={url}; pending=archive_next(BeautifulSoup(raw,'html.parser'),url)
    for _ in range(2):
        pending=[p for p in pending if p not in seen_pages]
        if not pending:break
        page=pending.pop(0);seen_pages.add(page)
        try:
            more,actual=client.get(page)
            AUDIT.add('officeArchivePages')
            links,_=parse_links(more,actual);deeper+=links+office_index_links(more,actual)
            pending+=archive_next(BeautifulSoup(more,'html.parser'),actual)
        except Exception as e:
            print('pagina archivio non letta',page,str(e)[:100])
            if error_kind(str(e)) in ('challenge','403','429','robots'):break
    rows=[]; seen=set(); documents=set(); doc_counts={False:0,True:0}
    def safe_links(pairs):
        return [(u,t) for u,t in pairs if urlsplit(u).netloc==urlsplit(url).netloc or (urlsplit(u).hostname or '').endswith(('.edu.it','.gov.it','.istruzione.it'))]
    baseline=candidate_queue(safe_links(found),8,2)
    supplement=[p for p in safe_links(found+deeper) if p[0] not in {u for u,_ in baseline}]
    # Reserve additional slots for deeper archive pages with no displacement of baseline.
    deep=candidate_queue([p for p in safe_links(deeper) if p[0] not in {u for u,_ in baseline}],3,1)
    remaining=[p for p in supplement if p[0] not in {u for u,_ in deep}]
    queue=baseline+deep+candidate_queue(remaining,max(0,12-sum(bool(candidate_title(t)) for _,t in baseline+deep)),max(0,3-sum(not candidate_title(t) for _,t in baseline+deep)))
    pdf_budget=[40]
    for link,title in queue:
        if link in seen:continue
        seen.add(link)
        try:items=office_documents(client,link,src,pdf_budget)
        except Exception as e:print('avviso ufficio non letto',link,str(e)[:100]);continue
        extra=not candidate_title(title)
        if extra:AUDIT.add('aiAlternativeLinksRead')
        for doc,label,text in items:
            if doc in documents or doc_counts[extra]>=(8 if extra else 32):continue
            documents.add(doc);doc_counts[extra]+=1
            if not notice_evidence(text) or not re.search(r'(?i)docent|supplenz|insegnant|personale ATA|assistente (?:amministrativo|tecnico)|collaborator[ei] scolastic',text):
                if extra:AUDIT.add('aiAlternativeRejectedEvidence')
                continue
            if EXCLUDE.search(label) or old_title(label) or not deadline_info(text)[0]:
                if extra:AUDIT.add('aiAlternativeRejectedDeadlineOrTitle')
                continue
            c=codes(label+' '+text)
            if not c and not re.search(r'(?i)personale ATA|infanzia|primaria|sostegno|assistente (?:amministrativo|tecnico)|collaborator[ei] scolastic',text):
                if extra:AUDIT.add('aiAlternativeRejectedRole')
                continue
            name=label if len(label)>8 and label.lower() not in ('download','scarica','documento') else ''
            if not c:
                c=re.search(r'(?i)personale ATA|infanzia|primaria|sostegno|assistente (?:amministrativo|tecnico)|collaborator[ei] scolastic',text)[0]
            headline='Interpello '+c+(' – '+name if name else '')
            r=qualify(src,doc,headline,text,c)
            if r:
                if extra:
                    AUDIT.add('alternativeAccepted')
                    assessment=AI.document_score(text)
                    # Semantic scores are diagnostic; explicit source evidence decides.
                    if assessment is not None:AI.accepted()
                rows.append(r)
            elif extra:AUDIT.add('aiAlternativeRejectedQualification')
    print('Ufficio territoriale:',src['school'],len(seen),'articoli,',len(documents),'documenti,',len(rows),'avvisi')
    return rows

def scan_public_portal(src,client):
    if not portal_index_url(src['url']):raise ValueError('Portale scolastico non autorizzato')
    raw,url=client.get(src['url'])
    if not portal_index_url(url):raise ValueError('Redirect portale fuori archivio scuola')
    soup=BeautifulSoup(raw,'html.parser')
    links={}
    for a in soup.select('a[href]'):
        link=urldefrag(urljoin(url,a['href']))[0]
        if not portal_document_url(link):continue
        context=''
        for parent in a.parents:
            if parent.name in ('html','body','main','[document]'):break
            unique={urldefrag(urljoin(url,x['href']))[0] for x in parent.select('a[href]') if portal_document_url(urldefrag(urljoin(url,x['href']))[0])}
            if len(unique)>1:break
            txt=clean(parent.get_text(' '))
            if len(txt)>3500:break
            context=txt
        day,exact=deadline_info(context)
        now=datetime.now(ROME)
        closed=bool(re.search(r'(?i)termine (?:di )?presentazione (?:della )?candidatura scaduto|interpello (?:revocato|annullato|chiuso)',context))
        closed=closed or bool((exact and exact<=now.strftime('%Y-%m-%dT%H:%M')) or (day and day<now.date().isoformat()))
        # Never let a duplicate with a closed status hide a potentially active card.
        if link not in links or (links[link][0] and not closed):links[link]=(closed,context)
    AUDIT.add('portalDocumentLinks',len(links))
    if not links:
        text=clean(soup.get_text(' '))
        if js_shell(url,text,bool(soup.select('a[href]'))):raise ValueError('Archivio richiede JavaScript')
        if re.search(r'(?i)nessun(?:[oa])? (?:interpello|risultato|pubblicazione)|\b0 risultati\b',text) and re.search(r'(?i)interpelli pubblicati',text):
            AUDIT.add('portalEmpty');return []
        raise ValueError('Archivio pubblico portale non riconosciuto')
    candidates=[link for link,v in links.items() if not v[0]]
    AUDIT.add('portalClosedSkipped',len(links)-len(candidates))
    # Prefer displayed newest-first ordering, rotating only when beyond the cap.
    if len(candidates)>10:
        start=(int(time.time()//1800)*10)%len(candidates)
        candidates=(candidates+candidates)[start:start+10]
    rows=[]
    for link in candidates:
        try:
            AUDIT.add('portalDocumentsAttempted')
            raw,actual=client.get(link,8_000_000)
            if not portal_document_url(actual) or not raw.startswith(b'%PDF-'):continue
            t=pdf_text(raw)
            if not notice_evidence(t) or not evidence_role(t) or not deadline_info(t)[0]:continue
            # Explicit deadline, role and original document required; caption
            # and dates in the index alone never qualify a notice.
            if EXCLUDE.search(t[:300]):continue
            r=qualify(src,actual,'Interpello – '+src['school']+' – '+(codes(t) or 'Supplenza'),t,codes(t))
            if r:rows.append(r)
        except Exception as e:
            AUDIT.add('portalDocumentErrors');print('documento portale non letto',link,str(e)[:100])
            if error_kind(str(e)) in ('challenge','403','429','robots'):break
    AUDIT.add('portalRows',len(rows))
    return rows

def scan(src):
    client=Client()
    if src['kind']=='portal':return scan_public_portal(src,client)
    if src['kind']=='regional_info':
        client.get(src['url']);return []
    if src['kind']=='web':
        url=src['url']
        title=src['heading']
        t=document_text(client,url)
        specific=bool(re.search(r'\.pdf(?:\?|$)',url,re.I) or (eligible_title(title) and (codes(title) or re.search(r'(?i)avviso|ricerca|manifestazione|supplenza (?:di|per)|posto|personale ATA',title))))
        if specific and notice_evidence(t) and deadline_info(t)[0] and not EXCLUDE.search(title) and not old_title(title) and (codes(t) or re.search(r'(?i)infanzia|primaria|sostegno|personale ATA|supplenz',t)):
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
        extra=not candidate_title(title)
        try:t=document_text(client,link)
        except Exception as e:print('documento non letto',link,str(e)[:100]);continue
        if extra:AUDIT.add('aiAlternativeLinksRead')
        if not notice_evidence(t) or not re.search(r'(?i)docent|insegnant|supplenz|candidatur|classe di concorso|reclutament|personale ATA|assistente (?:amministrativo|tecnico)|collaborator[ei] scolastic',t):
            if extra:AUDIT.add('aiAlternativeRejectedEvidence')
            continue
        # For newly discovered alternative formulations, require explicit class
        # and deadline evidence from the original text, and reject negative semantic matches.
        if extra:
            if not evidence_role(t):AUDIT.add('aiAlternativeRejectedRole');continue
            if not deadline_info(t)[0]:AUDIT.add('aiAlternativeRejectedDeadlineOrTitle');continue
            assessment=AI.document_score(t)
            # Do not veto an otherwise qualified notice solely on semantic similarity.
        pub=re.search(r'Pubblicazione avviso: (\d{2}/\d{2}/\d{4})',t)
        r=qualify(src,link,title,t,published=pub[1] if pub else '')
        if r:
            rows.append(r)
            if extra:
                AUDIT.add('alternativeAccepted')
                if assessment is not None:AI.accepted()
        elif extra:AUDIT.add('aiAlternativeRejectedQualification')
    return rows

def clean_school_sources(schools):
    result={}
    for r in schools:
        try:
            u=urlsplit(r.get('url','')); host=(u.hostname or '').lower()
            if u.scheme!='https' or not host or u.username or u.password or u.port not in (443,None):continue
            if not re.fullmatch(r'[a-z0-9.-]+',host) or '.' not in host or any(not part or part.startswith('-') or part.endswith('-') or len(part)>63 for part in host.split('.')) or re.search(r'\.(?:it|org|com|net|eu)-www\.',host):continue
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

def read_sources(path):
    if not Path(path).exists():return []
    with open(path,encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

HEALTH=None
FALLBACKS=[]
PLAN={}
def source_list():
    global HEALTH,FALLBACKS,PLAN
    HEALTH=Health()
    turn=int(os.getenv('GITHUB_RUN_NUMBER') or int(time.time()//1800))
    base=read_sources('sources.csv') or read_sources('sources_reference.csv')
    curated=read_sources('uffici41.csv')+read_sources('fonti42.csv')+read_sources('fonti43.csv')+read_sources('fonti44.csv')
    aliases=read_sources('aliases43.csv')+read_sources('aliases44.csv')
    base,base_replaced=replace_aliases(base,aliases)
    # Preserve the MIM registry and manually configured URLs; normalise geography.
    def normalized(s):
        return dict(s,region=region_name(s.get('region','')),kind='office' if s.get('kind')=='html' and re.match(r'^US[TRP]\b|^ATP\b',s.get('school',''),re.I) else s.get('kind','html'))
    curated+= [dict(url=a['new_url'],region=a['region'],province=a['province'],school=a['school'],kind='html') for a in aliases]
    all_fixed=list({source_key(s['url']):normalized(s) for s in base+curated}.values())
    fixed_keys={source_key(s['url']) for s in all_fixed}
    raw=read_sources('schools.csv')
    raw_updated,registry_replaced=replace_aliases(raw,aliases)
    schools=clean_school_sources(raw_updated)
    # A legacy domain is retired only if the corresponding modern school exists in the registry.
    modern={legacy_stem(s['url']) for s in schools+all_fixed if (urlsplit(s['url']).hostname or '').endswith('.edu.it')}
    legacy=[s for s in schools if (urlsplit(s['url']).hostname or '').endswith('.gov.it') and legacy_stem(s['url']) in modern and not urlsplit(s['url']).path.strip('/')]
    legacy_keys={source_key(s['url']) for s in legacy}
    schools=[dict(s,region=region_name(s['region'])) for s in schools if source_key(s['url']) not in fixed_keys|legacy_keys and region_name(s['region'])]
    selected={}
    # Main configured national and office/school sources are preserved, with temporary cooldown.
    for s in base:
        s=normalized(s)
        if HEALTH.due(s):selected[source_key(s['url'])]=s
    # Ensure one anchor per region, even if MIM CSV has no schools in that region.
    # Rotate other curated sources to expand provincial coverage without increasing by all sources at once.
    for region in REGIONS:
        if any(s['region']==region and s['kind']!='regional_info' for s in selected.values()):continue
        options=[s for s in all_fixed if s['region']==region and s['kind']!='regional_info' and HEALTH.due(s)]
        if options:
            best=min(options,key=lambda s:(s['kind']!='office',HEALTH.order(s,turn)))
            selected[source_key(best['url'])]=best
    # Trento/Bolzano: independent institutions, before the general rotation.
    for province in ('Trento','Bolzano'):
        candidates=[s for s in all_fixed if s['region']=='Trentino Alto Adige' and s['province']==province and s['kind']!='regional_info' and HEALTH.due(s)]
        if candidates:
            preferred=min(candidates,key=lambda s:(s['kind']!='office',HEALTH.order(s,turn)))
            selected[source_key(preferred['url'])]=preferred
    # Curated informational links are tracked separately and cannot yield notices.
    info=[s for s in all_fixed if s['kind']=='regional_info' and HEALTH.due(s)]
    for s in sorted(info,key=lambda s:HEALTH.order(s,turn))[:2]:selected[source_key(s['url'])]=s
    extra=[s for s in all_fixed if source_key(s['url']) not in selected and HEALTH.due(s)]
    recovery=[]
    focus=['Emilia Romagna']+sorted(HEALTH.missed_regions()-{'Emilia Romagna'})
    for region in focus:
        if len(recovery)>=3:break
        pool=[s for s in extra if s['region']==region and s['kind'] in ('html','portal')]
        chosen=alternate_sources(pool,[],HEALTH,min(2 if region=='Emilia Romagna' else 1,3-len(recovery)),[s for s in selected.values() if s['region']==region])
        for item in chosen:selected[source_key(item['url'])]=item;recovery.append(item)
    extra=[s for s in extra if source_key(s['url']) not in selected]
    # At most half the remaining curated slots favor recent productive sources,
    # leaving new and less-recently checked archives a chance.
    spare=8-len(recovery)
    hot=sorted([s for s in extra if HEALTH.productive(s)],key=lambda s:HEALTH.order(s,turn))[:spare//2]
    for item in hot:selected[source_key(item['url'])]=item
    for item in sorted([s for s in extra if source_key(s['url']) not in selected],key=lambda s:HEALTH.order(s,turn))[:spare-len(hot)]:
        selected[source_key(item['url'])]=item
    n=max(1,min(60,int(os.getenv('BATCH_SIZE','60'))))
    batch=HEALTH.school_batch(schools,n,turn,region_name)
    for s in batch:selected[source_key(s['url'])]=s
    FALLBACKS=[s for s in all_fixed+schools if source_key(s['url']) not in selected and HEALTH.due(s)]
    PLAN=dict(registryRows=len(raw),registryValid=len(schools),legacyRetired=len(legacy),schoolBatch=len(batch),curatedSources=len(all_fixed),aliasesApplied=base_replaced+registry_replaced,aliasesAvailable=len(aliases),recoveryAnchors=len(recovery),recoveryRegions=sorted({s['region'] for s in recovery}))
    print('Anagrafica:',len(raw),'URL in rotazione:',len(schools),'selezionati:',len(batch),'legacy con equivalente moderno:',len(legacy))
    if not raw:print('ATTENZIONE: manca schools.csv o è vuoto; attive le fonti regionali curate')
    return list(selected.values())

def main():
    api=os.getenv('SERVER_URL','').rstrip('/'); token=os.getenv('INGEST_TOKEN',''); dry=os.getenv('DRY_RUN')=='1'
    if not dry and (not api.startswith('https://') or not token):raise SystemExit('Configura SERVER_URL e INGEST_TOKEN')
    AUDIT.clear()
    AI.start()
    global HEALTH,FALLBACKS,PLAN
    HEALTH=None;FALLBACKS=[];PLAN={}
    sources=source_list(); rows={}; ok=failed=0; productive=[]
    def post(path,body):
        r=requests.post(api+path,json=body,headers={'Authorization':'Bearer '+token},timeout=30,allow_redirects=False)
        if r.status_code!=200:raise ValueError('Worker HTTP '+str(r.status_code))
        return r.json()
    web={'webStatus':'dry_run'} if dry else {}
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
            web['webStatus']='collector_error'
            print('Ricerca web non disponibile',type(e).__name__)
    # Results from online discovery also respect a previous robots/TLS/DNS backoff.
    if HEALTH:
        AUDIT.add('webPagesSuppressed',sum(s['kind']=='web' and not HEALTH.due(s) for s in sources))
        sources=[s for s in sources if HEALTH.due(s)]
    sources=list({source_key(s['url']):s for s in reversed(sources)}.values())[::-1]
    # Serialize same-host sources; modest concurrency across groups.
    def regions(items):
        return sorted({region_name(s.get('region','')) for s in items} - {''})
    completed=[]; errors={}; submission_conflicts=set()
    groups={}
    for s in sources:groups.setdefault(urlsplit(s['url']).netloc,[]).append(s)
    def group(items):
        out=[]
        for s in items:
            try:
                actual=HEALTH.canonical(s) if HEALTH else ''
                rr=scan(dict(s,url=actual)) if actual else scan(s)
                out.append((s,rr,None))
            except Exception as e:out.append((s,[],str(e)))
        return out
    def consume(result):
        nonlocal ok,failed
        for s,rr,e in result:
            if HEALTH:
                actual=HEALTH.canonical(s) or s['url']
                target=Client._canonical.get(actual,actual)
                HEALTH.record(s,e,canonical=target if target!=s['url'] else '',rows=len(rr))
            if e is not None:
                failed+=1
                if s['kind']=='web':AUDIT.add('webPagesFailed')
                category=error_kind(e)
                errors[category]=errors.get(category,0)+1
                print('FAIL',s['url'],e[:180]);continue
            completed.append(s)
            if rr:productive.append(s)
            if s['kind']=='web':
                AUDIT.add('webPagesRead');AUDIT.add('webQualifiedRows',len(rr))
            ok+=1; print('OK',s['url'],len(rr))
            if rr and s['kind']=='web' and (urlsplit(s['url']).hostname or '').endswith('.edu.it'):
                discovered.add('https://'+urlsplit(s['url']).hostname+'/')
            for r in rr:
                prior=rows.get(r['id'])
                if prior:
                    r['codes']=' '.join(sorted(set(prior['codes'].split()+r['codes'].split())))
                    if prior['deadline'] and not r['deadline']:r['deadline']=prior['deadline'];r['deadlineDay']=prior['deadlineDay']
                    # Explicit incompatible channels on the same notice are never resolved by arbitrary order.
                    def channel(x):return (x.get('method','unknown'),x.get('email',''),x.get('form',''))
                    a,b=channel(prior),channel(r)
                    if a[0]!='unknown' and b[0]!='unknown' and a!=b:submission_conflicts.add(r['id'])
                    if r['id'] in submission_conflicts:r.update(method='unknown',email='',form='')
                rows[r['id']]=r
    fallback=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(group,groups.values()):consume(result)
        if HEALTH:
            missed=set(REGIONS)-set(regions([s for s in completed if s['kind']!='regional_info']))
            tried={source_key(s['url']) for s in sources}
            failed_sources=[s for s in sources if s not in completed]
            secondary=[]
            for region in sorted(missed):
                options=[s for s in FALLBACKS if s['region']==region and source_key(s['url']) not in tried]
                picks=alternate_sources(options,failed_sources,HEALTH,2,[s for s in sources if s['region']==region])
                if picks:
                    fallback.append(picks[0]);tried.add(source_key(picks[0]['url']))
                    if len(picks)>1:secondary.append(picks[1])
            # First give each missing region one opportunity; then a second
            # independent origin, capped at ten total fallback attempts.
            fallback=(fallback+secondary)[:10]
            byhost={}
            for s in fallback:byhost.setdefault(urlsplit(s['url']).netloc,[]).append(s)
            for result in pool.map(group,byhost.values()):consume(result)
            sources.extend(fallback)
    if HEALTH and not dry:
        HEALTH.mark_regions(regions([s for s in sources if s['kind']!='regional_info']),regions([s for s in completed if s['kind']!='regional_info']))
        HEALTH.save()
    values=deduplicate_content(list(rows.values())); stats=dict(ok=ok,failed=failed,rows=len(values),configured=len(sources),qualityVersion=2,withDeadline=sum(bool(r['deadline']) for r in values),withCodes=sum(bool(r['codes']) for r in values),withDeadlineDay=sum(bool(r.get('deadlineDay')) for r in values));stats.update(AI.stats());stats.update(web);stats["contacts"]=sum(bool(r.get("email")) for r in values);stats['duplicatesRemoved']=len(rows)-len(values)
    information=[s for s in completed if s['kind']=='regional_info']
    completed=[s for s in completed if s['kind']!='regional_info']
    stats.update({k:0 for k in ('nationalChallenge','nationalFetchErrors','nationalTableRows','nationalExplicitEmpty','nationalDetailsAttempted','nationalDetailsRecognized','nationalDetailErrors','nationalUnknownMarkup','nationalRows','officeArchivePages','webQualifiedRows','webPagesRead','webPagesFailed','webPagesSuppressed','portalDocumentLinks','portalClosedSkipped','portalDocumentsAttempted','portalDocumentErrors','portalRows','portalEmpty','jsShellPages','aiWeakTitleCandidates','aiStrongTitleRescued','aiAlternativeLinksRead','aiAlternativeRejectedEvidence','aiAlternativeRejectedRole','aiAlternativeRejectedDeadlineOrTitle','aiAlternativeRejectedQualification','alternativeAccepted')})
    stats.update(AUDIT.snapshot())
    stats.update(collectorVersion='4.4',regionsPlanned=len(regions(sources)),regionsRead=len(regions(completed)),
        informationSourcesRead=len(information),regionsInformationRead=regions(information),sourcesWithNotices=len(productive),noticeRegions=regions(values),noticeRegionsCount=len(regions(values)),
        provincesRead=len({(region_name(s.get('region','')),s['province'].casefold()) for s in completed if s.get('province') and region_name(s.get('region',''))}),
        officesRead=sum(s['kind']=='office' for s in completed),failures=errors,
        forms=sum(r.get('method')=='form' for r in values),
        formLinks=sum(bool(r.get('form')) for r in values),
        officeContacts=sum(bool(r.get('officeEmail') or r.get('officePec')) for r in values))
    stats.update(PLAN)
    if HEALTH:stats.update(HEALTH.summary())
    stats.update(sourcesByRegion={r:sum(region_name(s.get('region',''))==r for s in completed) for r in REGIONS},
                 fallbackAttempts=len(fallback),regionsMissing=sorted(set(REGIONS)-set(regions(completed))),
                 regionsPlannedNames=regions(sources),regionsReadNames=regions(completed))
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
