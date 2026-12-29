"""Fetch only official source pages. Search snippets are never treated as notices."""
import csv,os,re,requests,time
from collections import Counter
from datetime import datetime, timezone
from territori41 import PROVINCES
from pathlib import Path
from urllib.parse import unquote
from urllib.parse import urlsplit,urldefrag
REGIONS="Abruzzo|Basilicata|Calabria|Campania|Emilia-Romagna|Friuli-Venezia Giulia|Lazio|Liguria|Lombardia|Marche|Molise|Piemonte|Puglia|Sardegna|Sicilia|Toscana|Trentino-Alto Adige|Umbria|Valle d'Aosta|Veneto".split('|')
TOPICS=['interpelli nazionali supplenze docenti','avvisi ricerca supplenti scuola secondaria','interpelli sostegno primaria','interpelli sostegno scuola secondaria','interpelli scuola infanzia','interpelli scuola primaria','interpelli ATA assistente amministrativo','interpelli collaboratore scolastico','supplenze urgenti docenti','avvisi disponibilità supplenze brevi']
QUERIES=['interpelli supplenze scuole '+r for r in REGIONS]+TOPICS

def daily_queries(day):
    # Keep one regional query per day, five rotating provinces and five national topics.
    regional=[('interpelli supplenze scuola "'+r+'" avvisi '+('ufficio scolastico territoriale' if (day+i)%2==0 else 'albo istituto docente ATA')) for i,r in enumerate(REGIONS)]
    local=['interpello supplenze scuole provincia di '+PROVINCES[(day*5+i)%len(PROVINCES)] for i in range(5)]
    return regional+local+TOPICS[day%2::2]

def official_host(h,known):
    if h in known:return True
    if h.endswith(('.edu.it','.istruzione.it')) or h=='mim.gov.it':return True
    return h.endswith('.gov.it') and bool(re.search(r'istruzion|scuol|(?:^|\.)us[rtp]|(?:^|\.)atp',h))

def relevant(h,title,url,known):
    if not official_host(h,known):return False
    if re.search(r'(?i)agenzia (?:delle )?entrate|interpello tributario|mobilit[àa] volontaria|iscrizioni (?:alunni|anno scolastico)|interpello fiscale',title):return False
    return (not title and h.endswith('.edu.it')) or bool(re.search(r'(?i)interpell|supplenz|ricerca (?:di )?(?:docent|insegnant|personale ata)|reclutamento (?:di )?docent|disponibilit.{0,30}(?:docent|insegnant|personale ata)|(?:avvis|band|albo|pubblicazion).{0,80}(?:docent|posto|classe di concorso)',title+' '+unquote(urlsplit(url).path).replace('-',' ').replace('_',' ')))

def host(url):
    return (urlsplit(url).hostname or '').lower().removeprefix('www.')

def search(q,key,domains=None,recent=True):
    payload=dict(query=q,search_depth='basic',auto_parameters=False,max_results=20,include_answer=False,include_raw_content=False,country='italy')
    if recent:payload['time_range']='month'
    if domains:payload['include_domains']=domains[:60]
    res=requests.post('https://api.tavily.com/search',headers={'Authorization':'Bearer '+key},
        json=payload,timeout=16,allow_redirects=False)
    res.raise_for_status()
    items=res.json()['results']
    if not isinstance(items,list):raise ValueError('Formato risultati Tavily non valido')
    return items

def search_domains(query,sources):
    # Queries for a specific region use known institutional portals there.
    # Do not constrain all five queries: unknown schools are still discoverable.
    norm=lambda x:re.sub(r'[^a-z]','',x.casefold())
    q=norm(query)
    result=[]
    for src in sources:
        region=norm(src.get('region') or '')
        province=norm(src.get('province') or '')
        if src.get('kind')=='regional_info':continue
        if not ((region and region in q) or (province and 'provinciadi'+province in q)):continue
        h=host(src['url'])
        if h and (h.endswith(('.edu.it','.gov.it','.istruzione.it')) or src.get('kind')=='office'):
            result.append((src.get('kind')!='office',h))
    return list(dict.fromkeys(h for _,h in sorted(result)))[:60]

def error_label(exc):
    # No exception body or request headers: keys and tokens stay private.
    response=getattr(exc,'response',None)
    status=getattr(response,'status_code',None)
    if type(status)==int:return 'http_'+str(status)
    if isinstance(exc,requests.exceptions.Timeout):return 'timeout'
    if isinstance(exc,requests.exceptions.ConnectionError):return 'connection'
    return type(exc).__name__

def discover(api,token,sources,stats):
    stats.update(webQueries=0,webErrors=0,webPages=0,onlineAI='off',webResults=0,webRejectedDomains=0,webRejectedTitles=0,webRejectedURLs=0,webDuplicateResults=0,webScopedQueries=0,webArchiveQueries=0,webSkipped=0,webStatus='starting',webErrorKinds={},webQueryOutcomes=[])
    key=(os.getenv('TAVILY_API_KEY') or '').strip()
    if not key:
        stats['webStatus']='missing_key';print('Tavily: chiave non configurata');return []
    def post(path,data):
        r=requests.post(api+path,json=data,headers={'Authorization':'Bearer '+token},timeout=35,allow_redirects=False)
        r.raise_for_status()
        return r.json()
    known={}
    reference=list(sources)
    for path in ('sources_reference.csv','uffici41.csv','fonti42.csv','fonti43.csv','fonti44.csv'):
        if Path(path).exists():
            with open(path,encoding='utf-8-sig',newline='') as f:reference.extend(csv.DictReader(f))
    for path in ('aliases43.csv','aliases44.csv'):
        if Path(path).exists():
            with open(path,encoding='utf-8-sig',newline='') as f:
                reference.extend(dict(url=a['new_url'],region=a['region'],province=a['province'],school=a['school'],kind='html') for a in csv.DictReader(f))
    if Path('schools.csv').exists():
        with open('schools.csv',encoding='utf-8-sig',newline='') as f:
            for s in csv.DictReader(f):
                try:
                    h=host(s['url'])
                    if h.endswith(('.edu.it','.gov.it','.istruzione.it')) and s.get('region') and s.get('province'):known[h]=s
                except ValueError:pass
    known.update({host(s['url']):s for s in reference})
    # On a shared institutional host, the query is not geographic proof.
    ambiguous=set()
    for s in reference:
        h=host(s['url'])
        if (s.get('region'),s.get('province'))!=(known[h].get('region'),known[h].get('province')):ambiguous.add(h)
    for h in ambiguous:known[h]=dict(school=h,region='',province='')
    for h in ('mim.gov.it','nuvola.madisoft.it','web.spaggiari.eu','madinterpello.portaleargo.it','interpelloweb.it'):
        if h in known:known[h]=dict(school=h,region='',province='')

    now=int(time.time())
    stats['webExpectedSlot']=(now%86400)//14400
    stats['webNextWindowUTC']=datetime.fromtimestamp((now//14400+1)*14400,timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    try:
        reservation=post('/reserve',{})
    except Exception as exc:
        stats['webErrors']=1;stats['webStatus']='reserve_error';stats['webErrorKinds']={error_label(exc):1}
        print('Tavily: prenotazione fallita',error_label(exc));return []
    if not isinstance(reservation,dict) or 'slot' not in reservation:
        stats['webStatus']='invalid_reservation';stats['webErrors']=1;return []
    slot=reservation['slot']
    if slot is None:
        stats['webStatus']='slot_already_used'
        print('Tavily: finestra gia riservata; prossima finestra',stats['webNextWindowUTC'])
        return []
    if type(slot)!=int or not 0<=slot<6:
        stats['webStatus']='invalid_reservation';stats['webErrors']=1;return []
    stats['webSlot']=slot
    errors=Counter()
    found={}; per_query=[]
    stats['webSkipped']=0
    for i,q in enumerate(daily_queries(int(time.time()//86400))[slot::6]):
        stats['webQueries']+=1
        domains=search_domains(q,reference) if i<3 else []
        recent=i!=4
        stats['webScopedQueries']+=int(bool(domains));stats['webArchiveQueries']+=int(not recent)
        try:items=search(q,key,domains,recent)
        except Exception as exc:
            stats['webErrors']+=1;errors[error_label(exc)]+=1
            stats['webQueryOutcomes'].append(dict(query=q,results=0,candidateURLs=0,status=error_label(exc),scoped=bool(domains),recent=recent))
            continue
        current=[]
        for item in items:
            stats['webResults']+=1
            try:
                url=urldefrag(item.get('url',''))[0]; h=host(url)
                parsed=urlsplit(url)
                if not url.startswith('https://') or len(url)>800 or not re.fullmatch('[a-z0-9.-]+',h) or parsed.username or parsed.password or parsed.port not in (443,None):
                    stats['webRejectedURLs']+=1;continue
                if not official_host(h,known):
                    stats['webRejectedDomains']+=1;continue
                title=' '.join((item.get('title') or '').split())[:220]
                if not relevant(h,title,url,known):
                    stats['webRejectedTitles']+=1
                    continue
                src=known.get(h,{})
                if url not in found:
                    found[url]=dict(url=url,kind='web',heading=title,school=src.get('school') or h,region=src.get('region',''),province=src.get('province',''))
                    current.append(url)
                else:stats['webDuplicateResults']+=1
            except (TypeError,ValueError,AttributeError):stats['webRejectedURLs']+=1;continue
        per_query.append(current)
        stats['webQueryOutcomes'].append(dict(query=q,results=len(items),candidateURLs=len(current),status='ok',scoped=bool(domains),recent=recent))
    stats['webErrorKinds']=dict(errors)
    stats['webStatus']='search_error' if stats['webErrors']==stats['webQueries'] else ('partial' if stats['webErrors'] else ('candidates' if found else ('filtered' if stats['webResults'] else 'no_results')))
    stats['webSkipped']=stats['webRejectedURLs']+stats['webRejectedDomains']+stats['webRejectedTitles']+stats['webDuplicateResults']
    print('Tavily:',stats['webQueries'],'query,',stats['webResults'],'risultati,',stats['webRejectedDomains'],'domini esclusi,',stats['webRejectedTitles'],'titoli esclusi,',stats['webDuplicateResults'],'duplicati')
    # Bounded result fetching; equal opportunity for all scheduled queries.
    chosen=[]
    for i in range(max((len(q) for q in per_query),default=0)):
        for q in per_query:
            if i<len(q) and len(chosen)<40:chosen.append(q[i])
    pages=[found[u] for u in chosen]
    pages.sort(key=lambda s:not re.search('interpell|supplenz',s['heading'],re.I))
    if pages and os.getenv('ENABLE_ONLINE_AI')=='1':
        try:
            order=post('/rank',{'titles':[x['heading'] for x in pages]})['order']
            if not isinstance(order,list) or not order:raise ValueError()
            indexes=[i for i in order if type(i)==int and 0<=i<len(pages)]
            if not indexes:raise ValueError()
            pages=[pages[i] for i in dict.fromkeys(indexes+list(range(len(pages))))]
            stats['onlineAI']='ready'
        except Exception:stats['onlineAI']='fallback'
    stats['webPages']=len(pages)
    print('Tavily stato:',stats['webStatus'],stats['webErrorKinds'])
    return pages
