"""Fetch only official source pages. Search snippets are never treated as notices."""
import csv,os,re,requests,time
from territori41 import PROVINCES
from pathlib import Path
from urllib.parse import urlsplit,urldefrag
REGIONS="Abruzzo|Basilicata|Calabria|Campania|Emilia-Romagna|Friuli-Venezia Giulia|Lazio|Liguria|Lombardia|Marche|Molise|Piemonte|Puglia|Sardegna|Sicilia|Toscana|Trentino-Alto Adige|Umbria|Valle d'Aosta|Veneto".split('|')
TOPICS=['interpelli nazionali supplenze docenti','avvisi ricerca supplenti scuola secondaria','interpelli sostegno primaria','interpelli sostegno scuola secondaria','interpelli scuola infanzia','interpelli scuola primaria','interpelli ATA assistente amministrativo','interpelli collaboratore scolastico','supplenze urgenti docenti','avvisi disponibilità supplenze brevi']
QUERIES=['interpelli supplenze scuole '+r for r in REGIONS]+TOPICS

def daily_queries(day):
    # Keep one regional query per day, five rotating provinces and five national topics.
    regional=[('interpelli supplenze scuola "'+r+'" avvisi '+('ufficio scolastico territoriale' if (day+i)%2==0 else 'albo istituto docente ATA')) for i,r in enumerate(REGIONS)]
    local=['interpello supplenze scuole provincia di '+PROVINCES[(day*5+i)%len(PROVINCES)] for i in range(5)]
    return regional+local+TOPICS[day%2::2]

def relevant(h,title,url,known):
    if not (h.endswith(('.edu.it','.gov.it','.istruzione.it')) or h in known):return False
    if h.endswith('.gov.it') and h not in known and h!='mim.gov.it' and not re.search(r'istruzion|scuol|(?:^|\.)us[rtp]|(?:^|\.)atp',h):return False
    if re.search(r'(?i)agenzia (?:delle )?entrate|interpello tributario|mobilit[àa] volontaria|iscrizioni (?:alunni|anno scolastico)|interpello fiscale',title):return False
    return (not title and h.endswith('.edu.it')) or bool(re.search(r'(?i)interpell|supplenz|ricerca (?:di )?docent|reclutamento (?:di )?docent|disponibilit.{0,30}(?:docent|insegnant|personale ata)',title+' '+urlsplit(url).path))

def host(url):
    return (urlsplit(url).hostname or '').lower().removeprefix('www.')

def search(q,key):
    res=requests.post('https://api.tavily.com/search',headers={'Authorization':'Bearer '+key},
        json=dict(query=q,search_depth='basic',auto_parameters=False,max_results=20,time_range='month',include_answer=False,include_raw_content=False),timeout=16,allow_redirects=False)
    res.raise_for_status()
    return res.json()['results']

def discover(api,token,sources,stats):
    stats.update(webQueries=0,webErrors=0,webPages=0,onlineAI='off')
    key=os.getenv('TAVILY_API_KEY')
    if not key:return []
    def post(path,data):
        r=requests.post(api+path,json=data,headers={'Authorization':'Bearer '+token},timeout=35,allow_redirects=False)
        r.raise_for_status()
        return r.json()
    known={}
    if Path('schools.csv').exists():
        with open('schools.csv',encoding='utf-8-sig',newline='') as f:
            for s in csv.DictReader(f):
                try:known[host(s['url'])]=s
                except ValueError:pass
    known.update({host(s['url']):s for s in sources})
    # On a shared institutional host, the query is not geographic proof.
    ambiguous=set()
    for s in sources:
        h=host(s['url'])
        if (s.get('region'),s.get('province'))!=(known[h].get('region'),known[h].get('province')):ambiguous.add(h)
    for h in ambiguous:known[h]=dict(school=h,region='',province='')
    for h in ('mim.gov.it','nuvola.madisoft.it','web.spaggiari.eu','madinterpello.portaleargo.it'):
        if h in known:known[h]=dict(school=h,region='',province='')

    slot=post('/reserve',{}).get('slot')
    if type(slot)!=int or not 0<=slot<6:return []
    stats['webSlot']=slot
    found={}; per_query=[]
    stats['webSkipped']=0
    for q in daily_queries(int(time.time()//86400))[slot::6]:
        stats['webQueries']+=1
        try:items=search(q,key)
        except Exception:stats['webErrors']+=1;continue
        current=[]
        for item in items:
            try:
                url=urldefrag(item.get('url',''))[0]; h=host(url)
                if not url.startswith('https://') or len(url)>800 or not re.fullmatch('[a-z0-9.-]+',h):continue
                if not h.endswith(('.edu.it','.gov.it','.istruzione.it')) and h not in known:continue
                title=' '.join((item.get('title') or '').split())[:220]
                if not relevant(h,title,url,known):
                    stats['webSkipped']+=1
                    continue
                src=known.get(h,{})
                if url not in found:
                    found[url]=dict(url=url,kind='web',heading=title,school=src.get('school') or h,region=src.get('region',''),province=src.get('province',''))
                    current.append(url)
            except (TypeError,ValueError):continue
        per_query.append(current)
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
    return pages
