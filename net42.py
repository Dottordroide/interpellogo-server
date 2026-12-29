"""Conservative HTTPS redirects. Canonical aliases or same school-domain migration only."""
from urllib.parse import urlsplit,urlunsplit
import re

def host(url):return (urlsplit(url).hostname or '').lower().rstrip('.')
def origin(url):
    u=urlsplit(url)
    return 'https://'+host(url)
def short(h):return h.removeprefix('www.')
def official_pair(a,b):
    a,b=short(a),short(b)
    if a==b:return True
    if a.endswith('.gov.it') and b.endswith('.edu.it'):
        return a[:-7]==b[:-7]
    return (a,b) in {('usrfvg.gov.it','usrfvg.regione.fvg.it'),('usrfvg.regione.fvg.it','usrfvg.gov.it')}
def redirect_allowed(current,target):
    try:
        u=urlsplit(target)
        return bool(u.scheme=='https' and u.hostname and not u.username and not u.password and u.port in (None,443)
                    and official_pair(host(current),host(target)))
    except ValueError:return False

def https_candidate(url):
    # Upgrade a published HTTP link to HTTPS; never actually request plaintext HTTP.
    try:
        u=urlsplit(url)
        if u.scheme=='http' and u.hostname and not u.username and not u.password and u.port in (None,80):
            return urlunsplit(('https',u.hostname,u.path,u.query,u.fragment))
        return url
    except ValueError:return ''

def legacy_stem(url):
    h=short(host(url))
    return h[:-7] if h.endswith(('.gov.it','.edu.it')) else ''
