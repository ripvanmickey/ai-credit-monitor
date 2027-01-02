import registry from './financial-sources.json' with {type:'json'};

export type Filing = {form:string, filed:string, url:string, via?:string};
type Flow = {revenue:number, ocf:number, capex:number};
type Report = Flow & {end:string, ref:string};
export type Issuer = {
  ticker:string, name:string, logo:string, yearEnd:number, currency:string, reports:Record<string,Filing>, ytd:Report[],
  check:{date:string, status:string, source:string|null, lastSuccess:string|null, updated?:string, indexUrl?:string},
  balance:{asOf:string, cash:number, currentAssets:number|null, currentLiabilities:number|null, assets:number,
    liabilities:number[], equity:number, endingCash:number|null, restricted:number[], rounding:number},
  maturity?:{asOf:string, scope:string, year:number, calendar?:boolean, amounts:number[], total:number}
};
export type Point = Flow & {end:string, refs:string[], fcf:number, spend:number|null, intensity:number, margin:number};
const sum=(numbers:number[])=>numbers.reduce((a,b)=>a+b,0);
const round=(x:number)=>Math.round(x*1000)/1000;
// Dates stay as disclosed. For 52/53-week years only, a close in the
// first ten days belongs to the preceding fiscal month (e.g. AVGO Nov 1).
const serial=(date:string)=>Number(date.slice(0,4))*12+Number(date.slice(5,7))-Number(+date.slice(8,10)<=10);
const month=(date:string)=>(serial(date)-1)%12+1;
const fy=(date:string,yearEnd:number)=>Math.floor((serial(date)-1)/12)+Number(month(date)>yearEnd);
const validDate=(d:string)=>/^\d{4}-\d\d-\d\d$/.test(d)&&Number.isFinite(Date.parse(d))&&new Date(d).toISOString().startsWith(d);
export const quarter=(end:string,yearEnd:number)=>1+((month(end)-yearEnd+9)%12)/3;
export function fiscal(end:string,yearEnd:number,ticker?:string){
  return 'FY'+(fy(end,yearEnd)-Number(ticker==='SFTBY'))+' Q'+quarter(end,yearEnd);
}
function point(end:string,refs:string[],revenue:number,ocf:number,capex:number):Point {
  const fcf=round(ocf-capex);
  return {end,refs:[...new Set(refs)].sort().reverse(),revenue,ocf,capex,fcf,spend:ocf>0?100*capex/ocf:null,
    intensity:100*capex/revenue,margin:100*fcf/revenue};
}
// Subtract only adjacent YTD periods within the same fiscal year. An opening
// partial year may supply a baseline without becoming an invented quarter.
export function series(company:Issuer,rolling=false):Point[]{
  const quarters:Point[]=[];
  company.ytd.forEach((r,i)=>{
    const prev=quarter(r.end,company.yearEnd)===1?undefined:company.ytd[i-1];
    if(!prev&&quarter(r.end,company.yearEnd)!==1)return;
    if(prev&&serial(r.end)-serial(prev.end)!==3)return;
    const delta=(k:keyof Flow)=>round(r[k]-(prev?.[k]??0));
    quarters.push(point(r.end,prev?[r.ref,prev.ref]:[r.ref],delta('revenue'),delta('ocf'),delta('capex')));
  });
  if(!rolling)return quarters;
  return quarters.flatMap((r,i)=>{
    if(i<3||serial(r.end)-serial(quarters[i-3].end)!==9)return [];
    const rows=quarters.slice(i-3,i+1);
    const total=(k:keyof Flow)=>round(sum(rows.map(x=>x[k])));
    return [point(r.end,rows.flatMap(x=>x.refs),total('revenue'),total('ocf'),total('capex'))];
  });
}
export function yearAgo(rows:Point[],r:Point){
  return rows.find(x=>serial(r.end)-serial(x.end)===12);
}
export function cashScenario(p:Point,decline:number){
  if(!(decline>=0&&decline<=100))throw Error('Invalid cash stress');
  return round(p.ocf-Math.abs(p.ocf)*decline/100-p.capex);
}
export function extraInterest(c:Issuer,index:number,bps:number){
  if(!Number.isInteger(index)||index<0||index>=5||!c.maturity||c.maturity.scope==='withInterest')return null;
  if(!(bps>=0&&bps<=1000))throw Error('Invalid interest shock');
  return c.maturity.amounts[index]*bps/10000;
}
export function indexName(ticker:string,url?:string){
  if(url==='https://stocks-agent.dataknobs.com/sec-filings/'+ticker)return 'DataKnobs';
  if(url==='https://fundamentalfinance.com/companies/'+ticker)return 'Fundamental Finance';
  return null;
}
function validSource(c:Issuer,end:string,f:Filing){
  const info=registry[c.ticker as keyof typeof registry];
  if(!info||!/^https:\/\/[^\s,"<>]+$/.test(f.url))return false;
  const url=new URL(f.url);
  if(url.username||url.password||url.port)return false;
  const edgar=url.host==='www.sec.gov'&&!!info.cik&&
    new RegExp('^/Archives/edgar/data/'+info.cik+'/\\d{18}/[\\w.-]+\\.html?$').test(url.pathname);
  const issuer=(info.sources as string[]).some(s=>f.url.startsWith('https://'+s+'/'));
  if(f.via!==undefined){
    if(!edgar||!('archive' in info)||!['10-Q','10-K'].includes(f.form))return false;
    const id=url.pathname.split('/').at(-2)!;
    const accession=[id.slice(0,10),id.slice(10,12),id.slice(12)].join('-');
    if(f.via!=='https://companiesmarketcap.com/'+info.archive+'/sec-reports-'+
        f.form.replace('-','').toLowerCase()+'/'+accession+'/')return false;
  }
  if(f.form==='FWP')return edgar&&c.ticker==='SPCX';
  if(f.form==='IFRS')return issuer&&c.ticker==='SFTBY';
  if(f.form==='IR')return issuer&&c.ticker!=='SFTBY';
  return (edgar||issuer)&&f.form===(quarter(end,c.yearEnd)===4?'10-K':'10-Q');
}
export function verify(data:{units:string,reviewed:string,companies:Issuer[]},expected:string[]=Object.keys(registry)){
  const today=new Date().toISOString().slice(0,10);
  if(!validDate(data.reviewed)||data.reviewed>today||data.units!=='local millions'||
      data.companies.length!==expected.length||expected.length!==Object.keys(registry).length||
      new Set(expected).size!==expected.length)throw Error('Invalid financial snapshot or coverage');
  const seen=new Set<string>();
  for(const c of data.companies){
    const check=(ok:boolean,label:string)=>{if(!ok)throw Error(c.ticker+' · '+label)};
    const info=registry[c.ticker as keyof typeof registry];
    check(!seen.has(c.ticker)&&expected.includes(c.ticker)&&!!info&&c.yearEnd===info.yearEnd&&c.currency===info.currency,'identity');
    seen.add(c.ticker);
    const log=c.check;
    check(log.indexUrl===undefined||(log.source==='mirror'&&'archive' in info&&
      !!indexName(c.ticker,log.indexUrl)),'filing index');
    check(validDate(log.date)&&log.date<=today&&['ok','review','unavailable'].includes(log.status)&&
      (log.lastSuccess===null||(validDate(log.lastSuccess)&&log.lastSuccess<=log.date))&&
      (log.status==='ok'?log.lastSuccess===log.date&&['sec','issuer','mirror'].includes(log.source??''):log.source===null)&&
      (!log.updated||validDate(log.updated)&&log.updated<=data.reviewed&&log.updated<=log.date),'collection status');
    for(const [end,f] of Object.entries(c.reports)){
      check(validDate(end)&&validDate(f.filed)&&end<=f.filed&&f.filed<=data.reviewed,'filing date '+end);
      check(validSource(c,end,f),'source or form '+end);
    }
    for(const [i,r] of c.ytd.entries()){
      const samePeriod=month(r.end)===month(r.ref)||(c.ticker==='SPCX'&&c.reports[r.ref]?.form==='FWP');
      const day=+r.end.slice(8);
      check(validDate(r.end)&&(day<=10||day>=20)&&Number.isInteger(quarter(r.end,c.yearEnd))&&
        !!c.reports[r.ref]&&r.end<=r.ref&&samePeriod,'report '+r.end);
      check(!i||serial(r.end)-serial(c.ytd[i-1].end)===3,'quarter gap');
      check([r.revenue,r.ocf,r.capex].every(Number.isFinite)&&r.revenue>0&&r.capex>=0,'flows');
    }
    const rows=series(c),ttm=series(c,true);
    check(ttm.length>=1&&rows.every(r=>r.revenue>0&&r.capex>=0),'quarterly totals');
    for(const row of ttm.filter(r=>month(r.end)===c.yearEnd)){
      const fy=c.ytd.find(r=>r.end===row.end)!;
      check(row.revenue===fy.revenue&&row.ocf===fy.ocf&&row.capex===fy.capex,'annual tie-out');
    }
    const b=c.balance,d=c.maturity;
    check(b.asOf===rows.at(-1)?.end&&!!c.reports[b.asOf]&&c.ytd.at(-1)?.ref===b.asOf,'balance date');
    check([b.cash,b.assets,b.equity,...b.liabilities].every(Number.isFinite)&&b.assets>0&&b.cash>=0&&b.cash<=b.assets&&
      b.liabilities.length>0&&b.liabilities.every(x=>x>=0)&&Math.abs(sum(b.liabilities)+b.equity-b.assets)<=.00001,'balance sheet');
    check(b.currentAssets===null||b.currentLiabilities===null?
      c.ticker==='DLR'&&b.currentAssets===null&&b.currentLiabilities===null:
      Number.isFinite(b.currentAssets)&&Number.isFinite(b.currentLiabilities)&&b.currentAssets>=b.cash&&
      b.currentAssets<=b.assets&&b.currentLiabilities>0,'current ratio');
    check(b.rounding>=0&&b.rounding<=(c.ticker==='ORCL'?50:0)&&b.restricted.every(n=>Number.isFinite(n)&&n>=0)&&
      (b.endingCash===null?b.restricted.length===0:Number.isFinite(b.endingCash)&&
      Math.abs(b.cash+sum(b.restricted)-b.endingCash)<=b.rounding+.00001),'cash reconciliation');
    if(!d)continue;
    check(!!c.reports[d.asOf]&&d.asOf<=b.asOf&&d.year===(d.calendar?+d.asOf.slice(0,4):fy(d.asOf,c.yearEnd)+Number(month(d.asOf)===c.yearEnd)),'maturity date');
    check(['longDebt','notes','borrowings','totalDebt','withInterest'].includes(d.scope)&&d.amounts.length===6&&
      d.amounts.every(x=>Number.isFinite(x)&&x>=0)&&round(sum(d.amounts))===d.total&&d.total>0,'debt tie-out');
  }
}

export function cashCSV(companies:Issuer[]){
  const lines=[['ticker','period_end','view','revenue_m','ocf_m','cash_capex_m','fcf_m','capex_over_ocf_pct',
    'capex_over_revenue_pct','fcf_margin_pct','source_period_ends','source_filing_dates','filings','currency','source_types','filing_copies']];
  for(const c of companies)for(const rolling of [false,true])for(const row of series(c,rolling)){
    const filings=row.refs.map(d=>c.reports[d]);
    lines.push([c.ticker,row.end,rolling?'TTM':'Q',String(row.revenue),String(row.ocf),String(row.capex),String(row.fcf),
      row.spend?.toFixed(4)??'',row.intensity.toFixed(4),row.margin.toFixed(4),row.refs.join(' '),filings.map(f=>f.filed).join(' '),
      filings.map(f=>f.url).join(' '),c.currency,filings.map(f=>f.form).join(' '),[...new Set(filings.map(f=>f.via).filter(Boolean))].join(' ')]);
  }
  return lines.map(row=>row.join(',')).join('\r\n')+'\r\n';
}
