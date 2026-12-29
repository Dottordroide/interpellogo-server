"""Rotazione con stato locale: nessun database nuovo e nessun dato dei candidati."""
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from net42 import redirect_allowed

def key(url):
    u=urlsplit(url)
    return urlunsplit((u.scheme.lower(),u.netloc.lower(),u.path.rstrip('/') or '/',u.query,''))

def error_kind(error):
    for name,p in [('challenge',r'pagina di verifica|challenge page'),('js_required',r'archivio richiede javascript'),('dns',r'name or service|name resolution|nodename|getaddrinfo|NXDOMAIN|no address associated with hostname'),
                   ('tls',r'SSL|certificat'),('robots',r'robots.txt non consente|crawl-delay'),
                   ('403',r'\b403\b'),('429',r'\b429\b'),('redirect',r'redirect'),
                   ('404',r'\b404\b'),('timeout',r'timed out|timeout')]:
        if re.search(p,error,re.I):return name
    return 'other'

class Health:
    def __init__(self,path=None,now=None):
        self.path=Path(path or os.getenv('SOURCE_STATE_PATH','.collector-state/sources42.json'))
        self.now=int(time.time()) if now is None else now
        self.entries={};self.regions={}
        try:
            raw=json.loads(self.path.read_text())
            if isinstance(raw,dict) and raw.get('version')==1:
                self.entries={k:v for k,v in raw.get('sources',{}).items() if isinstance(v,dict) and int(v.get('last',0))>=self.now-90*86400}
                self.regions={k:v for k,v in raw.get('regions',{}).items() if isinstance(v,dict) and int(v.get('last',0))>=self.now-7*86400}
        except (OSError,ValueError,TypeError,AttributeError):pass
    def entry(self,s):return self.entries.get(key(s['url']),{})
    def due(self,s):return int(self.entry(s).get('next',0))<=self.now
    def order(self,s,turn=0):
        e=self.entry(s)
        return (int(e.get('last',0)),hashlib.sha256((str(turn)+'|'+key(s['url'])).encode()).hexdigest())
    def canonical(self,s):
        e=self.entry(s); url=e.get('canonical','')
        return url if url and int(e.get('success',0))>=self.now-7*86400 and redirect_allowed(s['url'],url) else ''
    def record(self,s,error=None,canonical='',rows=0):
        k=key(s['url']); old=self.entries.get(k,{})
        if error is None:
            self.entries[k]=dict(last=self.now,success=self.now,failures=0,next=0,status='ok',lastRows=rows,lastHit=self.now if rows else int(old.get('lastHit',0)),totalRows=int(old.get('totalRows',0))+rows)
            if canonical and canonical!=s['url'] and redirect_allowed(s['url'],canonical):
                self.entries[k]['canonical']=canonical
        else:
            kind=error_kind(error); count=min(12,int(old.get('failures',0))+1)
            base={'challenge':6*3600,'js_required':86400,'dns':86400,'tls':86400,'403':86400,'robots':3*86400,'429':6*3600,'redirect':86400,'404':86400,'timeout':1800}.get(kind,3600)
            wait=min(14*86400,base*2**min(4,count-1))
            self.entries[k]=dict(last=self.now,success=int(old.get('success',0)),failures=count,next=self.now+wait,status=kind,lastRows=int(old.get('lastRows',0)),lastHit=int(old.get('lastHit',0)),totalRows=int(old.get('totalRows',0)))
    def mark_regions(self,planned,read):
        for r in planned:self.regions[r]={'last':self.now,'read':r in read}
    def missed_regions(self):
        return {r for r,v in self.regions.items() if not v.get('read') and int(v.get('last',0))>=self.now-86400}
    def save(self):
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'version':1,'sources':self.entries,'regions':self.regions},separators=(',',':'),sort_keys=True))
            os.replace(tmp,self.path)
        except OSError as e:print('Stato fonti non salvato:',type(e).__name__)
    def productive(self,s):
        hit=int(self.entry(s).get('lastHit',0))
        return hit>0 and hit>=self.now-7*86400
    def school_batch(self,schools,n,turn,region_name):
        due=[s for s in schools if self.due(s)]
        groups={}
        for s in due:groups.setdefault(region_name(s['region']),[]).append(s)
        seen=set(); chosen=[]
        regions=sorted(groups)
        if regions:regions=regions[turn%len(regions):]+regions[:turn%len(regions)]
        for r in regions:
            if len(chosen)>=n:break
            # Oldest attempt first, including across provinces.
            s=min(groups[r],key=lambda s:self.order(s,turn))
            chosen.append(s);seen.add(key(s['url']))
        # Maximum 20% additional seats for recently productive sources.
        productive=[s for s in due if self.productive(s) and key(s['url']) not in seen]
        for s in sorted(productive,key=lambda s:self.order(s,turn))[:min(n//5,max(0,n-len(chosen)))]:
            chosen.append(s);seen.add(key(s['url']))
        for s in sorted(due,key=lambda s:self.order(s,turn)):
            if len(chosen)>=n:break
            if key(s['url']) not in seen:chosen.append(s);seen.add(key(s['url']))
        return chosen
    def summary(self):
        return dict(productiveSources7d=sum(int(v.get('lastHit',0))>0 and int(v.get('lastHit',0))>=self.now-7*86400 for v in self.entries.values()),stateSources=len(self.entries),canonicalConfirmed=sum(bool(v.get('canonical')) for v in self.entries.values()),stateCooldown=sum(int(v.get('next',0))>self.now for v in self.entries.values()),
                    stateSuccess7d=sum(int(v.get('success',0))>=self.now-7*86400 and int(v.get('success',0))>0 for v in self.entries.values()))
