"""Public notice metadata. Never infer a destination from a school name."""
import re
from urllib.parse import urlsplit

MAIL=re.compile(r'(?i)(?<![\w.+-])[\w.+-]+@[a-z0-9.-]+\.[a-z]{2,12}\b')
SEND=re.compile(r'(?i)(?:spedire|far pervenire|recapitare|invia\w*|trasmett\w*|inoltr\w*|perveni\w*|present\w*|candidatur\w*|domand[ae])[^;]{0,135}$')
FORM=re.compile(r'(?i)(?:compil\w*|utilizz\w*|esclusivamente|tramite|attraverso|acced\w*)[^.;]{0,55}(?:piattaforma|portale|google form|form\b|modulo (?:online|on.line)|link seguente|seguente link|google moduli|argo mad|nuvola)')
DOCS={'cv':r'curriculum|\bc\.?v\b','id':r'(documento|carta) (?:di |d[’\x27])?identit','degree':r'copia (?:del )?titolo di studio','form':r'modulo (?:allegato|firmato)|allegato [ab]\b|modello di domanda'}

def contacts(text):
    t=' '.join(text.split())
    # Repair common PDF line breaks only for institutional mailboxes.
    t=re.sub(r'(?i)\b([a-z]{2}[a-z0-9]{8})\s*@\s*(pec\.\s*)?istruzione\s*\.\s*it\b',
             lambda m:m[1]+'@'+('pec.' if m[2] else '')+'istruzione.it',t)
    hints={'method':'unknown','email':'','form':'','documents':[k for k,v in DOCS.items() if re.search(v,t,re.I)]}
    found=set()
    for m in MAIL.finditer(t):
        before=t[max(0,m.start()-155):m.start()]
        if SEND.search(before) and not re.search(r'(?i)informazioni|chiarimenti|non (?:invia|saranno|trasmett|inoltr|present|è consentito|si accettano)|non.{0,30}ammess|vietato|non utilizz|responsabile|privacy|assistenza',before):
            found.add(m[0].lower())
    portal=FORM.search(t)
    if portal or re.search(r'(?i)non (?:sono |saranno )?(?:accettate|ammesse|prese in considerazione).{0,80}(?:e-?mail|posta elettronica)',t):
        if portal:
            hints['method']='form'
            link=re.search(r'https://[^\s<>"\]]+',t[portal.start():portal.end()+300])
            if link:
                url=link[0].rstrip('.,;)')
                try:
                    if urlsplit(url).hostname and urlsplit(url).username is None and urlsplit(url).password is None and len(url)<600:hints['form']=url
                except ValueError:pass
    elif len(found)==1:
        address=found.pop()
        if len(address)<200 and address.isascii():
            hints.update(email=address,method='pec' if re.search(r'@pec\.|\.pec\.|@pecmail\.',address) or re.search(r'(?i)\bPEC\s*[:\-]?\s*'+re.escape(address),t) else 'email')
    # Only literal, quoted instructions. Do not synthesise mandatory subjects.
    subject=re.search(r'(?i)\boggetto\b\s*(?:della (?:mail|domanda)\s*)?[:\-]?\s*[«"“]([^"»”]{3,180})["»”]',t)
    if subject:hints['subjectHint']=subject[1]
    phone=re.search(r'(?i)\b(?:tel(?:efono)?\.?|centralino)\s*[:.]?\s*((?:\+39[ ]?)?0\d{1,4}[ /.-]?\d{4,8})\b',t)
    if phone:hints['phone']=phone[1]
    # Expose only institutional service mailboxes as supplementary contacts.
    for a in MAIL.findall(t):
        if re.fullmatch(r'(?i)[a-z]{2}[a-z0-9]{8}@(?:pec\.)?istruzione\.it',a):
            hints.setdefault('officePec' if '@pec.' in a.lower() else 'officeEmail',a.lower())
    return hints
