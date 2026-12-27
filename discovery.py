"""Fetch only official source pages. Search snippets are never treated as notices."""
import csv,os,re,requests
from pathlib import Path
from urllib.parse import urlsplit,urldefrag
REGIONS="Abruzzo|Basilicata|Calabria|Campania|Emilia-Romagna|Friuli-Venezia Giulia|Lazio|Liguria|Lombardia|Marche|Molise|Piemonte|Puglia|Sardegna|Sicilia|Toscana|Trentino-Alto Adige|Umbria|Valle d'Aosta|Veneto".split('|')
TOPICS=['interpelli nazionali supplenze docenti','avvisi ricerca supplenti scuola secondaria','interpelli sostegno primaria','interpelli sostegno scuola secondaria','interpelli scuola infanzia','interpelli scuola primaria','interpelli ATA assistente amministrativo','interpelli collaboratore scolastico','supplenze urgenti docenti','avvisi disponibilità supplenze brevi']
QUERIES=['interpelli supplenze scuole '+r for r in REGIONS]+TOPICS

def host(url):
    return (urlsplit(url).hostname or '').lower().removeprefix('www.')

def search(q,key):
    res=requests.post('https://api.tavily.com/search',headers={'Authorization':'Bearer '+key},
        json=dict(query=q,search_depth='basic',auto_parameters=False,max_results=20,time_range='week',include_answer=False,include_raw_content=False),timeout=16,allow_redirects=False)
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
    slot=post('/reserve',{}).get('slot')
    if type(slot)!=int or not 0<=slot<6:return []
    stats['webSlot']=slot
    found={}
    for q in QUERIES[slot::6]:
        stats['webQueries']+=1
        try:items=search(q,key)
        except Exception:stats['webErrors']+=1;continue
        for item in items:
            try:
                url=urldefrag(item.get('url',''))[0]; h=host(url)
                if not url.startswith('https://') or len(url)>800 or not re.fullmatch('[a-z0-9.-]+',h):continue
                if not h.endswith(('.edu.it','.gov.it')) and h not in known:continue
                title=' '.join((item.get('title') or '').split())[:220]
                src=known.get(h,{})
                found[url]=dict(url=url,kind='web',heading=title,school=src.get('school') or h,region=src.get('region',''),province=src.get('province',''))
            except (TypeError,ValueError):continue
    pages=list(found.values())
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
