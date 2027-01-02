import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { cashCSV, cashScenario, extraInterest, fiscal, indexName, quarter, series, verify, yearAgo } from '../ui/financial-model.ts';
import data from '../ui/financials.json' with {type:'json'};
import worker from '../dist/server/index.js';

verify(data);
assert.equal(indexName('DLR','https://stocks-agent.dataknobs.com/sec-filings/DLR'),'DataKnobs');
assert.equal(indexName('DLR','https://fundamentalfinance.com/companies/DLR'),'Fundamental Finance');
assert.equal(indexName('AVGO','https://stocks-agent.dataknobs.com/sec-filings/DLR'),null);
assert.equal(indexName('DLR'),null);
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
assert.equal(extraInterest({...find('AMZN'),maturity:{scope:'withInterest'}},1,100),null);
assert.equal(extraInterest({...find('MSFT'),maturity:undefined},1,100),null);
assert.equal(extraInterest({...find('CRWV'),maturity:{amounts:[2433,10974]}},1,100),109.74);
assert.equal(extraInterest(find('CRWV'),5,100),null);
assert.equal(extraInterest({...find('MSFT'),maturity:{amounts:[4400,0]}},1,500),0);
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
    if(prior)assert.equal(quarter(prior.end,company.yearEnd),quarter(r.end,company.yearEnd));
  }
}
for(const corrupt of [
  c=>c.balance.cash=-1,c=>c.balance.equity++,c=>c.maturity.total++,
  c=>c.currency='JPY',c=>c.ticker='FAKE',c=>c.check.status='wrong',
  c=>c.check.indexUrl='https://example.com/companies/'+c.ticker,
  c=>c.reports[c.ytd.at(-1).ref].url='https://www.sec.gov/Archives/edgar/data/2488/000000248826000191/amd-20260926.htm',
  c=>c.ytd.splice(2,1),c=>c.ytd[3].capex=-1,c=>c.ytd[3].ocf=null,
  c=>c.reports[c.ytd.at(-1).ref].url='https://example.com/fake',
  c=>c.reports[c.ytd.at(-1).ref].filed='2099-01-01'
]){
  const copy=structuredClone(data);
  corrupt(copy.companies[0]);
  assert.throws(()=>verify(copy));
}
// Public filing copies must be bound to the same issuer, form and accession.
const copies=structuredClone(data);
const digital=copies.companies.find(c=>c.ticker==='DLR');
const secFile=digital.reports['2026-09-30'];
secFile.via='https://companiesmarketcap.com/digital-realty/sec-reports-10q/0001104659-26-120710/';
verify(copies);
assert(cashCSV([digital]).split('\r\n').some(line=>line.includes('DLR,2026-09-30,Q')&&line.endsWith(secFile.via)));
secFile.via=secFile.via.replace('120710','120701');
assert.throws(()=>verify(copies));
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
assert.equal(find('SFTBY').currency,'JPY');
assert.equal(fiscal('2026-09-30',3,'SFTBY'),'FY2026 Q2');
assert.equal(fiscal('2026-11-01',10),'FY2026 Q4');
assert.equal(fiscal('2027-01-02',12),'FY2026 Q4');
assert.equal(point('SFTBY','2026-09-30').ocf,-87438);
assert.equal(point('SFTBY','2026-09-30').capex,908940);
assert.equal(point('NBIS','2026-09-30').ocf,-273);
assert.equal(point('NBIS','2026-09-30').capex,7300.4);
assert.equal(point('IREN','2026-09-30').capex,4824);
assert.equal(point('SPCX','2026-09-30',true).ocf,6785-4120+13097);
assert.equal(point('DLR','2026-09-30').ocf,382.259);
assert.equal(point('INTC','2026-09-26').ocf,5082);
assert.equal(point('AMD','2026-09-26').ocf,1202);
assert.equal(point('EQIX','2026-09-30').capex,1568);
assert.equal(point('AVGO','2026-11-01').capex,945);
assert.equal(point('NVDA','2026-10-25').revenue,115844);
assert.equal(find('DLR').balance.currentLiabilities,null);
assert.throws(()=>verify({...data,companies:data.companies.slice(1)}));
assert.throws(()=>verify(data,seed.entities.map(e=>e.id==='AMZN'?'FAKE':e.id)));
const universe=seed.entities.map(e=>e.id).sort();
assert.equal(universe.length,16);
assert.deepEqual(data.companies.map(c=>c.ticker).sort(),universe);
assert.deepEqual([...new Set(records.map(r=>r.split(',')[0]))].sort(),universe);
assert(records.every(r=>r.split(',')[13]===(r.startsWith('SFTBY,')?'JPY':'USD')));
const log=JSON.parse(await readFile('dist/pages/financials/checks.json','utf8'));
assert.deepEqual(log.map(c=>c.ticker).sort(),universe);
for(const c of data.companies){
  const status=log.find(entry=>entry.ticker===c.ticker);
  assert.equal(status.periodEnd,c.ytd.at(-1).end);
  assert.equal(status.report.url,c.reports[status.periodEnd].url);
  assert.equal(status.indexUrl,c.check.indexUrl);
  assert.equal(series(c,true).at(-1).end,status.periodEnd);
  assert((await readFile('dist/pages/cycle/logo-'+c.logo+'.png')).length>100);
}
assert((await readFile('dist/pages/panel.html','utf8')).includes('/financials/?company='));
console.log('PASS: '+universe.length+' issuers, checks, links, logos, currencies and '+records.length+' CSV lines.');
