"""Small testable 4.3 helpers. No new runtime dependencies."""
import re
from collections import Counter
from threading import Lock
from urllib.parse import urlsplit, urljoin, urldefrag

class Audit:
    def __init__(self):
        self.data=Counter()
        self.lock=Lock()
    def add(self,name,count=1):
        with self.lock:self.data[name]+=count
    def clear(self):
        with self.lock:self.data.clear()
    def snapshot(self):
        with self.lock:return dict(self.data)

AUDIT=Audit()

def challenge_page(raw):
    if not raw or raw.startswith(b'%PDF-'):return False
    html=raw[:24000].decode('utf-8','replace')
    title=re.search(r'<title[^>]*>\s*([^<]+)',html,re.I)
    title=title[1].strip() if title else ''
    return bool(re.search(r'(?i)^(?:just a moment|one moment, please|attention required|access denied|verifica di sicurezza|checking your browser)',title)
                or re.search(r'(?i)please wait while your request is being verified|checking your browser before accessing|enable javascript and cookies to continue|<form[^>]+(?:id=["\']challenge-form|action=["\'][^"\']*/cdn-cgi/challenge-platform)',html))

def root_identity(url):
    u=urlsplit(url)
    return (u.hostname or '').lower().removeprefix('www.') if not u.path.strip('/') and not u.query else ''

def replace_aliases(sources,aliases):
    # Only explicit root aliases verified outside the crawler; never guess TLDs.
    index={root_identity(a['old_url']):a for a in aliases if root_identity(a['old_url']) and root_identity(a['new_url']) and a['new_url'].startswith('https://')}
    changed=0; result=[]
    for src in sources:
        a=index.get(root_identity(src['url']))
        if a:
            result.append(dict(src,url=a['new_url'],school=a['school'],region=a['region'],province=a['province']))
            changed+=1
        else:result.append(src)
    return result,changed

def archive_next(soup,url):
    # Follow real pagination on the same origin, not guessed page numbers or search/login URLs.
    options=[]
    previous=urlsplit(url)
    for a in soup.select('a[href]'):
        rel=a.get('rel',[])
        label=' '.join(a.get_text(' ').split()).lower()
        cls=' '.join(a.get('class',[])).lower()
        if 'next' not in rel and 'next' not in cls.split() and label not in ('successiva','pagina successiva','avanti','next','older posts','articoli precedenti','« precedenti','›','»'):continue
        link=urldefrag(urljoin(url,a['href']))[0]
        u=urlsplit(link)
        if u.scheme!='https' or u.netloc!=previous.netloc or link==url:continue
        if re.search(r'login|accesso|autenticazione|candidatura|wp-admin',u.path,re.I):continue
        # Paths must stay inside the same archive, or query pagination of that archive.
        def base(p):return re.sub(r'/page/\d+/?$','',p.rstrip('/')).rstrip('/') or '/'
        if base(u.path)!=base(previous.path):continue
        if u.path==previous.path and not re.search(r'(?:^|&)(?:page|paged|start|offset|p|limitstart)=\d+',u.query,re.I):continue
        options.append(link)
    return list(dict.fromkeys(options))
