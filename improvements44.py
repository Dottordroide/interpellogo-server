"""Small deterministic helpers for recovery and public archive diagnostics."""
import re
from urllib.parse import urlsplit, parse_qs

def origin_family(url):
    h=(urlsplit(url).hostname or '').lower().removeprefix('www.')
    # Territorial offices can share infrastructure. Avoid depending on the
    # same government network for every recovery attempt when alternatives exist.
    for family in ('istruzioneer.gov.it','istruzionelombardia.gov.it','istruzioneveneto.gov.it','usr.sicilia.it'):
        if h==family or h.endswith('.'+family):return family
    return h

def alternate_sources(options, failed, health, limit=2, already=()):
    failed_hosts={(urlsplit(s['url']).hostname or '').lower().removeprefix('www.') for s in failed}
    families={origin_family(s['url']) for s in list(failed)+list(already)}
    eligible=[s for s in options if s.get('kind')!='regional_info' and health.due(s) and (urlsplit(s['url']).hostname or '').lower().removeprefix('www.') not in failed_hosts]
    chosen=[]
    for _ in range(limit):
        fresh=[s for s in eligible if origin_family(s['url']) not in {origin_family(x['url']) for x in chosen}]
        if not fresh:break
        best=min(fresh,key=lambda s:(origin_family(s['url']) in families, not health.productive(s), s['kind'] not in ('office','portal'),health.order(s)))
        chosen.append(best);families.add(origin_family(best['url']))
    return chosen

def portal_index_url(url):
    try:
        u=urlsplit(url)
        return bool(u.scheme=='https' and u.hostname=='interpelloweb.it' and not u.username and not u.password and u.port in (None,443)
                    and re.fullmatch(r'/interpelli-supplenze/istituto/[a-zA-Z0-9]{10}/?',u.path) and not u.query)
    except ValueError:return False

def portal_document_url(url):
    try:
        u=urlsplit(url);q=parse_qs(u.query)
        return bool(u.scheme=='https' and u.hostname=='interpelloweb.it' and not u.username and not u.password and u.port in (None,443)
                    and u.path.rstrip('/')=='/interpelli-supplenze/download/interpelloweb'
                    and set(q)=={'cgw_docid','cgw_id'} and all(len(v)==1 and re.fullmatch(r'\d{1,15}',v[0]) for v in q.values()))
    except ValueError:return False

def js_shell(url,text,has_links=False):
    h=(urlsplit(url).hostname or '').lower().removeprefix('www.')
    if h not in ('nuvola.madisoft.it','madinterpello.portaleargo.it','web.spaggiari.eu','interpelloweb.it'):return False
    return not has_links and len(text)<700 and bool(re.search(r'(?i)javascript (?:non [èe] abilitato|is disabled|is not enabled)|abilita (?:js|javascript) per far funzionare|enable javascript to run',text))
