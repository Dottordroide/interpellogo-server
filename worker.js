const json=(data,status=200)=>Response.json(data,{status,headers:{'Cache-Control':'no-store'}});
export default {async fetch(req,env){
 try {
  const u=new URL(req.url), now=Math.floor(Date.now()/1000);
  if(req.method==='GET' && u.pathname==='/health'){
   const run=await env.DB.prepare('SELECT updated,stats FROM runs WHERE id=1').first();
   return json({ok:true,updated:run?.updated||0,stats:run?JSON.parse(run.stats):null});
  }
  if(req.method==='GET' && u.pathname==='/notices'){
   const offset=Number(u.searchParams.get('offset')||0); if(!Number.isInteger(offset)||offset<0||offset>10000)return json({error:'offset'},400);
   const run=await env.DB.prepare('SELECT updated,stats FROM runs WHERE id=1').first();
   const italy=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date()).replace(' ','T');
   const {results}=await env.DB.prepare("SELECT payload FROM notices WHERE id LIKE 'srv2_%' AND seen>=? AND (deadline='' OR deadline>?) AND (COALESCE(json_extract(payload,'$.deadlineDay'),'')='' OR json_extract(payload,'$.deadlineDay')>=?) AND (deadline<>'' OR COALESCE(json_extract(payload,'$.deadlineDay'),'')<>'' OR seen>=?) ORDER BY CASE WHEN deadline<>'' THEN 0 ELSE 1 END, seen DESC,id LIMIT 201 OFFSET ?").bind(now-21*86400,italy,italy.slice(0,10),now-72*3600,offset).all();
   return json({rows:results.slice(0,200).map(x=>JSON.parse(x.payload)),next:results.length>200?offset+200:null,updated:run?.updated||0,stats:run?JSON.parse(run.stats):null});
  }
  if(req.method==='POST' && ['/ingest','/complete'].includes(u.pathname)){
   if(!env.INGEST_TOKEN||req.headers.get('Authorization')!==`Bearer ${env.INGEST_TOKEN}`)return json({error:'Unauthorized'},401);
   const raw=await req.text(); if(raw.length>500000)return json({error:'Too large'},413); const body=JSON.parse(raw);
   if(u.pathname==='/complete'){
    const stats=body.stats;if(!stats||!Number.isInteger(stats.ok)||!Number.isInteger(stats.failed)||!Number.isInteger(stats.rows))return json({error:'stats'},400);
    if(stats.ok<1)return json({error:'No source succeeded'},400);
    await env.DB.prepare('INSERT INTO runs(id,updated,stats) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET updated=excluded.updated,stats=excluded.stats').bind(now,JSON.stringify(stats)).run();
    return json({ok:true});
   }
   if(!Array.isArray(body.rows)||body.rows.length>40)return json({error:'rows'},400);
   const stmts=[];
   for(const r of body.rows){
    if(!r||typeof r.id!=='string'||!/^srv2_[a-f0-9]{40}$/.test(r.id)||r.id.length>120||typeof r.url!=='string'||!r.url.startsWith('https://')||typeof r.title!=='string'||r.title.length>500||JSON.stringify(r).length>10000)return json({error:'invalid row'},400);
    if(r.deadline&&!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(r.deadline))return json({error:'deadline'},400);
    if(r.deadlineDay&&!/^\d{4}-\d{2}-\d{2}$/.test(r.deadlineDay))return json({error:'deadlineDay'},400);
    const safe={id:r.id,title:r.title,url:r.url,region:String(r.region||''),province:String(r.province||''),codes:String(r.codes||''),description:String(r.description||'').slice(0,3000),deadline:String(r.deadline||''),deadlineDay:String(r.deadlineDay||''),qualityVersion:2,sourceArea:String(r.sourceArea||''),method:'unknown',email:'',verified:false,attachments:[]};
    stmts.push(env.DB.prepare('INSERT INTO notices(id,payload,deadline,seen) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,deadline=excluded.deadline,seen=excluded.seen WHERE notices.payload<>excluded.payload OR notices.seen<excluded.seen-43200').bind(safe.id,JSON.stringify(safe),safe.deadline,now));
   }
   if(stmts.length)await env.DB.batch(stmts); return json({ok:true,count:stmts.length});
  }
  return json({error:'Not found'},404);
 }catch(e){console.error(String(e));return json({error:'Service unavailable'},503);}
}};
