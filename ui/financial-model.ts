export type Filing = {form:string, filed:string, url:string};
type Flow = {revenue:number, ocf:number, capex:number};
type Report = Flow & {end:string, ref:string};
export type Issuer = {
  ticker:string, name:string, logo:string, yearEnd:number, reports:Record<string,Filing>, ytd:Report[],
  balance:{asOf:string, cash:number, currentAssets:number, currentLiabilities:number, assets:number,
    liabilities:number[], equity:number, endingCash:number, restricted:number[], rounding:number},
  maturity:{asOf:string, scope:string, year:number, amounts:number[], total:number}
};
export type Point = Flow & {end:string, refs:string[], fcf:number, spend:number|null, intensity:number, margin:number};
const sum=(numbers:number[])=>numbers.reduce((a,b)=>a+b,0);
const round=(x:number)=>Math.round(x*1000)/1000;
const month=(date:string)=>Number(date.slice(5,7));
const serial=(date:string)=>Number(date.slice(0,4))*12+month(date);
const validDate=(d:string)=>/^\d{4}-\d\d-\d\d$/.test(d)&&Number.isFinite(Date.parse(d))&&new Date(d).toISOString().startsWith(d);
export const quarter=(end:string,yearEnd:number)=>1+((month(end)-yearEnd+9)%12)/3;
export function fiscal(end:string,yearEnd:number){
  return 'FY'+(Number(end.slice(0,4))+Number(month(end)>yearEnd))+' Q'+quarter(end,yearEnd);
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
  if(!Number.isInteger(index)||index<0||index>=5||c.maturity.scope==='withInterest')return null;
  if(!(bps>=0&&bps<=1000))throw Error('Invalid interest shock');
  return c.maturity.amounts[index]*bps/10000;
}
export function verify(data:{units:string,reviewed:string,companies:Issuer[]}){
  if(!validDate(data.reviewed)||data.units!=='USD millions'||!data.companies.length)throw Error('Invalid financial snapshot');
  const seen=new Set<string>();
  for(const c of data.companies){
    const check=(ok:boolean,label:string)=>{if(!ok)throw Error(c.ticker+' · '+label)};
    check(!seen.has(c.ticker)&&/^[A-Z]+$/.test(c.ticker)&&c.yearEnd>0&&c.yearEnd<=12,'identity');
    seen.add(c.ticker);
    for(const [end,f] of Object.entries(c.reports)){
      check(validDate(end)&&validDate(f.filed)&&end<=f.filed&&f.filed<=data.reviewed,'filing date '+end);
      check(/^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/\d+\/\d{18}\/[\w.-]+\.htm(l)?$/.test(f.url),'source '+end);
      check(f.form===(month(end)===c.yearEnd?'10-K':'10-Q'),'form '+end);
    }
    for(const [i,r] of c.ytd.entries()){
      check(validDate(r.end)&&Number.isInteger(quarter(r.end,c.yearEnd))&&!!c.reports[r.ref]&&r.end<=r.ref&&month(r.end)===month(r.ref),'report '+r.end);
      check(!i||serial(r.end)-serial(c.ytd[i-1].end)===3,'quarter gap');
      check([r.revenue,r.ocf,r.capex].every(Number.isFinite)&&r.revenue>0&&r.capex>=0,'flows');
    }
    const rows=series(c),ttm=series(c,true);
    check(ttm.length>=5&&rows.every(r=>r.revenue>0&&r.capex>=0),'quarterly totals');
    for(const row of ttm.filter(r=>month(r.end)===c.yearEnd)){
      const fy=c.ytd.find(r=>r.end===row.end)!;
      check(row.revenue===fy.revenue&&row.ocf===fy.ocf&&row.capex===fy.capex,'annual tie-out');
    }
    const b=c.balance,d=c.maturity;
    check(b.asOf===rows.at(-1)?.end&&!!c.reports[b.asOf],'balance date');
    check(b.currentAssets>=b.cash&&b.cash>=0&&b.currentLiabilities>0&&b.currentAssets<=b.assets&&
      sum(b.liabilities)+b.equity===b.assets,'balance sheet');
    check(b.rounding>=0&&b.rounding<=50&&Math.abs(b.cash+sum(b.restricted)-b.endingCash)<=b.rounding,'cash reconciliation');
    check(!!c.reports[d.asOf]&&d.asOf<=b.asOf&&d.year===Number(d.asOf.slice(0,4))+Number(month(d.asOf)>=c.yearEnd),'maturity date');
    check(['longDebt','notes','borrowings','totalDebt','withInterest'].includes(d.scope)&&d.amounts.length===6&&
      d.amounts.every(x=>Number.isFinite(x)&&x>=0)&&sum(d.amounts)===d.total,'debt tie-out');
  }
}

export function cashCSV(companies:Issuer[]){
  const lines=[['ticker','period_end','view','revenue_usd_m','ocf_usd_m','cash_capex_usd_m','fcf_usd_m','capex_over_ocf_pct','capex_over_revenue_pct','fcf_margin_pct','source_period_ends','source_filing_dates','filings']];
  for(const c of companies)for(const rolling of [false,true])for(const row of series(c,rolling)){
    lines.push([c.ticker,row.end,rolling?'TTM':'Q',String(row.revenue),String(row.ocf),String(row.capex),String(row.fcf),
      row.spend?.toFixed(4)??'',row.intensity.toFixed(4),row.margin.toFixed(4),row.refs.join(' '),row.refs.map(d=>c.reports[d].filed).join(' '),row.refs.map(d=>c.reports[d].url).join(' ')]);
  }
  return lines.map(row=>row.join(',')).join('\r\n')+'\r\n';
}
