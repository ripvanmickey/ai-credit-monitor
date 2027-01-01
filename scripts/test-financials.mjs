import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { cashScenario, extraInterest, fiscal, series, verify, yearAgo } from '../ui/financial-model.ts';
import data from '../ui/financials.json' with {type:'json'};
import worker from '../dist/server/index.js';

verify(data);
const find=id=>data.companies.find(c=>c.ticker===id);
const point=(id,end,ttm=false)=>series(find(id),ttm).find(r=>r.end===end);
const ms=point('MSFT','2026-09-30',true);
assert.equal(fiscal(ms.end,6),'FY2027 Q1');
assert.equal(fiscal('2026-11-30',5),'FY2027 Q2');
assert.equal(fiscal('2024-02-29',5),'FY2024 Q3');
assert.equal(ms.ocf,182935-45057+58000);
assert.equal(ms.capex,115948-19394+39367);
assert.equal(ms.fcf,59957);
assert.equal(point('MSFT','2026-06-30').capex,115948-80146);
assert.equal(point('ORCL','2026-11-30').ocf,29510-23103);
assert.equal(point('ORCL','2026-11-30',true).fcf,-43171);
assert.equal(point('META','2026-09-30').revenue,64601);
assert.equal(point('GOOGL','2026-09-30').capex,51355);
assert.equal(point('AMZN','2026-09-30',true).capex,215192);
assert.equal(point('AMZN','2026-09-30',true).ocf,168300);
assert.equal(point('CRWV','2025-06-30').ocf,-251.251);
assert.equal(point('CRWV','2025-06-30').spend,null);
assert.equal(cashScenario(ms,0),59957);
assert.equal(cashScenario(ms,20),20781.4);
assert.throws(()=>cashScenario(ms,101));
assert.equal(extraInterest(find('AMZN'),1,100),null);
assert.equal(extraInterest(find('CRWV'),1,100),109.74);
assert.equal(extraInterest(find('CRWV'),5,100),null);
assert.equal(extraInterest(find('MSFT'),1,500),0);
assert.throws(()=>extraInterest(find('META'),1,-1));
for(const company of data.companies){
  const quarters=series(company);
  const ttm=series(company,true);
  assert.equal(ttm.length,quarters.length-3);
  for(const r of [...quarters,...ttm]){
    assert(r.refs.every(ref=>company.reports[ref]));
    assert(Math.abs(r.fcf-r.ocf+r.capex)<.0001);
    assert(cashScenario(r,25)<=cashScenario(r,0));
    const prior=yearAgo(quarters,r);
    if(prior)assert.equal(prior.end.slice(5,7),r.end.slice(5,7));
  }
}
for(const corrupt of [
  c=>c.balance.cash++,c=>c.balance.equity++,c=>c.maturity.total++,
  c=>c.ytd.splice(2,1),c=>c.ytd[3].capex=-1,c=>c.ytd[3].ocf=null,
  c=>c.reports[c.ytd.at(-1).ref].url='https://example.com/fake',
  c=>c.reports[c.ytd.at(-1).ref].filed='2099-01-01'
]){
  const copy=structuredClone(data);
  corrupt(copy.companies[0]);
  assert.throws(()=>verify(copy));
}
const env={BUCKET:{get:async()=>null,put:async()=>{}}};
const get=(path,opts)=>worker.fetch(new Request('https://test.invalid'+path,opts),env);
for(const path of ['/financials/','/financials/index.html','/financials/?company=CRWV']){
  assert.match(await (await get(path)).text(),/research-shell/);
}
assert.equal((await get('/financials')).status,302);
assert.match(await (await get('/financials/?research-panel=1')).text(),/financials-root/);
const base=process.env.PAGES_BASE_PATH??'/ai-credit-monitor';
for(const path of ['financials/index.html','financials/panel.html','cycle/panel.html','panel.html']){
  const html=await readFile('dist/pages/'+path,'utf8');
  assert(html.includes('content="'+base+'"'));
  if(path==='cycle/panel.html')assert(html.includes('href="'+base+'/financials/"'));
  if(path==='financials/panel.html')assert(html.includes(base+'/cycle/financials.css?v='));
}
// Saved sector stories and immutable archived observations must survive a round-trip.
const seed=await(await get('/api/snapshot')).json();
const put=async mutate=>{
  const payload=structuredClone(seed);
  payload.checkedAt=new Date().toISOString();
  payload.revision='test-financials';
  mutate(payload);
  return get('/api/snapshot',{method:'PUT',headers:{'Content-Type':'application/json','If-Match':seed.revision},body:JSON.stringify(payload)});
};
const result=await put(()=>{});
assert.equal(result.status,200,(await result.text()).slice(0,120));
assert.equal((await put(p=>p.events.push({...p.events[0],id:'bogus-sector',entityId:undefined}))).status,400);
assert.equal((await put(p=>p.tradeStudy.series[0].rows[0].tradeCount++)).status,400);
if(seed.tradeStudy.historyFrom){
  const oldRow=s=>s.series.flatMap(series=>series.rows).find(r=>r.asOf<s.from);
  if(oldRow(seed.tradeStudy))assert.equal((await put(p=>oldRow(p.tradeStudy).tradeIds=['edited'])).status,400);
}
console.log('PASS: YTD, TTM, funding scenarios, balance and debt reconciliation, disclosure links, routes and snapshot validation.');
const csv=await readFile('dist/pages/financials/cash-flows.csv','utf8');
const [header,...records]=csv.trim().split(/\r?\n/);
assert.equal(records.length,data.companies.reduce((n,c)=>n+series(c).length+series(c,true).length,0));
assert(records.every(line=>line.split(',').length===header.split(',').length&&!/undefined|NaN|Infinity/.test(line)));
assert(records.some(r=>r.startsWith('AMZN,2026-09-30,TTM,797455,168300,215192,-46892,')));
assert(records.some(r=>r.startsWith('CRWV,2025-06-30,Q,')&&r.split(',')[7]===''));
console.log('PASS: CSV has '+records.length+' data lines with per-period SEC source references.');
