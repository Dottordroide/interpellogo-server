"""CPU-only semantic ranking; no inference API, no candidate data or remote code."""
import os
from threading import RLock

MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
REVISION = 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
QUERIES = {
    'notice': [
        'avviso di interpello per reclutare docenti supplenti con domanda entro una scadenza',
        'ricerca urgente di insegnanti o personale ATA disponibilità per incarichi di supplenza scuola',
        'avviso pubblico per conferimento supplenza posti vacanti docente sostegno assistente amministrativo collaboratore scolastico',
        'esito graduatoria nomina già assegnata revoca interpello informativa privacy regolamento',
        'orientamento iscrizioni studenti progetti scolastici riunioni corsi concorsi per esperti',
    ],
    'page': [
        'elenco degli interpelli e avvisi per il reclutamento di docenti supplenti',
        'albo online bacheca pubblica avvisi e notizie personale scolastico',
        'offerte di supplenza e manifestazioni di disponibilità insegnanti',
        'orario lezioni calendario scolastico iscrizioni studenti mensa viaggi didattici',
        'informativa privacy contatti modulistica generica esiti graduatorie',
    ],
}

class SemanticAI:
    def __init__(self):
        self.lock=RLock(); self.model=None; self.refs={}; self.cache={}; self.state='disabled'
        self.counts={'aiScored':0,'aiBatches':0,'aiExtraCandidates':0,'aiExtraAccepted':0,'aiDocumentsScored':0,'aiErrors':0}
    @property
    def ready(self): return self.model is not None
    def start(self):
        if os.getenv('ENABLE_AI','0')!='1':
            print('AI semantica disattivata: ricerca tradizionale'); return
        try:
            import torch
            from sentence_transformers import SentenceTransformer
            torch.set_num_threads(2)
            model=SentenceTransformer(MODEL, revision=REVISION, device='cpu', trust_remote_code=False, model_kwargs={'use_safetensors':True})
            model.max_seq_length=128
            self.model=model
            self.refs={kind:model.encode(q,normalize_embeddings=True,show_progress_bar=False) for kind,q in QUERIES.items()}
            self.state='ready'
            print('AI semantica attiva: '+MODEL+' (CPU)')
        except Exception as e:
            self.model=None; self.state='fallback'; self.counts['aiErrors']+=1
            print('AI non disponibile: ricerca tradizionale ('+type(e).__name__+')')
    def scores(self, kind, texts):
        if not self.ready:return {}
        # Batch embedding and serialize model use; bound memory and work per page.
        keys=list(dict.fromkeys(t[:700] for t in texts if t.strip()))[:120]
        with self.lock:
            if not self.ready:return {}
            try:
                fresh=[t for t in keys if (kind,t) not in self.cache]
                if fresh:
                    import numpy as np
                    vectors=self.model.encode(fresh,batch_size=24,normalize_embeddings=True,show_progress_bar=False)
                    sims=vectors @ self.refs[kind].T
                    for t,s in zip(fresh,sims):
                        pos=float(np.max(s[:3])); neg=float(np.max(s[3:])); self.cache[kind,t]=(pos,pos-neg)
                    self.counts['aiScored']+=len(fresh); self.counts['aiBatches']+=1
                out={t:self.cache[kind,t] for t in keys}
                if len(self.cache)>15000:self.cache.clear()
                return out
            except Exception as e:
                self.model=None; self.state='fallback'; self.counts['aiErrors']+=1
                print('AI errore inferenza: ricerca tradizionale ('+type(e).__name__+')'); return {}
    def extras(self,n):
        with self.lock:self.counts['aiExtraCandidates']+=n
    def accepted(self):
        with self.lock:self.counts['aiExtraAccepted']+=1
    def document_score(self,text):
        if not self.ready:return None
        snippet=text[:700]
        scores=self.scores('notice',[snippet])
        if snippet in scores:
            with self.lock:self.counts['aiDocumentsScored']+=1
            return scores[snippet]
        return None
    def stats(self):
        with self.lock:return dict(aiMode=self.state,**self.counts)

AI=SemanticAI()
