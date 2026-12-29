"""Conservative extraction; contacts never substitute for explicit submission instructions."""
import re
from urllib.parse import urlsplit

MAIL=re.compile(r'(?i)(?<![\w.+-])[\w.+-]+@[a-z0-9.-]+\.[a-z]{2,12}\b')
ACTION=r'(?:spedire|far pervenire|recapitare|invia\w*|trasmett\w*|inoltr\w*|perveni\w*|present\w*|candidatur\w*|domand[ae]|istan[zz]\w*|disponibilit[aà])'
SUBMIT=re.compile(r'(?i)(?:spedire|far pervenire|recapitare|invia\w*|trasmett\w*|inoltr\w*|perveni\w*|present\w*)[^;!?]{0,180}$|(?:candidatur\w*|domand[ae]|istan[zz]\w*|disponibilit[aà])[^;!?]{0,80}(?:via|tramite|a mezzo|mediante|al(?:l[’\x27]| seguente)|indirizzo|all[’\x27]indirizzo|a\s*:)\s*[^;!?]{0,45}$')
NEG=re.compile(r'(?i)(?:per (?:ulteriori )?(?:informazioni|chiarimenti)|assistenza|responsabile|privacy|non\s+(?:invia\w*|trasmett\w*|inoltr\w*|present\w*|saranno|sono|è consentito|si accettano|utilizz\w*)|vietat\w*|non.{0,30}ammess)')
PORTAL=r'(?:piattaforma|portale|google forms?|moduli google|google moduli|form(?:\s+online)?\b|modulo (?:online|on.line)|argo\s+mad|nuvola|axios)'
PORTAL_ACTION=re.compile(r'(?i)(?:'+ACTION+r'|compil\w*|acced\w*)[^.;!?]{0,180}(?:tramite|mediante|attraverso|esclusivamente|utilizz\w*|sul|sulla|al seguente)[^.;!?]{0,80}'+PORTAL+r'|(?:compil\w*|acced\w*)[^.;!?]{0,70}'+PORTAL)
FORM_ONLY=re.compile(r'(?i)(?:esclusivamente|unicamente|solo)\s+(?:tramite|mediante|attraverso|utilizzando|sul(?:la)?)\b[^.;!?]{0,80}'+PORTAL+r'|non (?:sono |saranno )?(?:accettat\w*|ammess\w*|prese in considerazione).{0,80}(?:e-?mail|posta elettronica)')
DOCS={'cv':r'curriculum|\bc\.?v\b','id':r'(documento|carta) (?:di |d[’\x27])?identit','degree':r'copia (?:del )?titolo di studio','form':r'modulo (?:allegato|firmato)|allegato [ab]\b|modello di domanda'}
INSTITUTIONAL=re.compile(r'(?i)[a-z]{2}[a-z0-9]{8}@(?:pec\.)?istruzione\.it')
def is_pec(address,context):
    return bool(re.search(r'@pec\.|\.pec\.|@pecmail\.|@postacert\.',address) or re.search(r'(?i)\bPEC\s*[:\-]?\s*(?:\()?'+re.escape(address),context))
def valid_form(url):
    try:
        p=urlsplit(url)
        return bool(p.scheme=='https' and p.hostname and not p.username and not p.password and p.port in (None,443) and len(url)<600)
    except ValueError:return False
def contacts(text):
    t=' '.join(text.split())
    t=re.sub(r'(?i)\b([a-z]{2}[a-z0-9]{8})\s*@\s*(pec\.\s*)?istruzione\s*\.\s*it\b',lambda m:m[1]+'@'+('pec.' if m[2] else '')+'istruzione.it',t)
    result={'method':'unknown','email':'','form':'','documents':[k for k,v in DOCS.items() if re.search(v,t,re.I)]}
    found=set()
    for m in MAIL.finditer(t):
        address=m[0].lower()
        # A previous sentence or a separate informational clause is not a submission instruction.
        before=t[max(0,m.start()-250):m.start()]
        before=re.split(r'(?<!\d)[;!?]|(?<!\d)\.\s+(?=[A-ZÀ-Ü])',before)[-1]
        # An alternative address following an authorized address is ambiguous, not a second contact.
        alternate=bool(re.search(r'(?i)\b(?:oppure|ovvero|o|e/o|in alternativa)\s*(?:via\s+)?(?:pec|peo|e-?mail|posta elettronica)?\s*[:\-(]*\s*$',before))
        if (SUBMIT.search(before) or (alternate and found)) and not NEG.search(before):
            found.add(address)
        if INSTITUTIONAL.fullmatch(address) and address.isascii():
            result.setdefault('officePec' if is_pec(address,before) else 'officeEmail',address)
    portal=PORTAL_ACTION.search(t)
    form_only=bool(FORM_ONLY.search(t))
    # A form linked as a downloadable attachment does not override an explicitly named inbox.
    if portal and NEG.search(t[max(0,portal.start()-40):portal.start()]):portal=None
    if portal and (form_only or not found):
        result['method']='form'
        window=t[portal.start():portal.end()+320]
        urls=[m.rstrip('.,;)»') for m in re.findall(r'https://[^\s<>"\]]+',window)]
        # Never route a candidate to a PDF/DOCX or to a generic unrelated link.
        urls=[u for u in dict.fromkeys(urls) if valid_form(u) and not re.search(r'\.(?:pdf|docx?|odt)(?:[?#]|$)',u,re.I)]
        if len(urls)==1:result['form']=urls[0]
    elif not form_only and len(found)==1 and not portal:
        address=next(iter(found))
        if len(address)<200 and address.isascii():result.update(email=address,method='pec' if is_pec(address,t) else 'email')
    # Explicit simultaneous or alternative channels remain unresolved rather than selecting arbitrarily.
    subject=re.search(r'(?i)\boggetto\b\s*(?:della (?:mail|domanda)\s*)?[:\-]?\s*[«"“]([^"»”]{3,180})["»”]',t)
    if subject:result['subjectHint']=subject[1]
    phone=re.search(r'(?i)\b(?:tel(?:efono)?\.?|centralino)\s*[:.]?\s*((?:\+39[ ]?)?0\d{1,4}[ /.-]?\d{4,8})\b',t)
    if phone:result['phone']=phone[1]
    return result
