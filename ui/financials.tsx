import {useState,useSyncExternalStore} from 'react';
import {createRoot} from 'react-dom/client';
import {ArrowUpRight,Download,ArrowDown,ArrowUp,RotateCcw} from 'lucide-react';
import {Bar,Line,CartesianGrid,ComposedChart,ReferenceLine,XAxis,YAxis,Tooltip} from 'recharts';
import {ChartContainer} from './components/chart';
import {getLanguage} from './i18n';
import {researchPath} from './navigation';
import data from './financials.json';
import {cashCSV,series,yearAgo,extraInterest,cashScenario,fiscal,indexName,type Issuer,type Point} from './financial-model';

const companies:Issuer[]=data.companies;
const downloadURL=researchPath('')?researchPath('/financials/cash-flows.csv?v='+data.reviewed):
  'data:text/csv;charset=utf-8,'+encodeURIComponent(cashCSV(companies));
const tr=(zh:string,en:string,ja:string)=>({zh,en,ja})[getLanguage()];
const money=(x:number)=>number(x/1000);
const number=(x:number)=>x.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const percent=(x:number|null)=>x===null?'—':x.toFixed(1)+'%';
const sign=(x:number)=>x>0?'+':'';
const names=()=>({
  revenue:tr('营业收入','Revenue','売上高'),ocf:tr('经营现金流','Operating cash flow','営業CF'),
  capex:tr('现金资本开支','Cash CapEx','現金設備投資'),fcf:tr('自由现金流','Free cash flow','フリーCF'),
  spend:tr('资本开支 / 经营现金流','CapEx / OCF','設備投資 / 営業CF'),
  intensity:tr('资本开支 / 收入','CapEx / sales','設備投資 / 売上高'),
  margin:tr('自由现金流率','FCF margin','フリーCF率')
});
const units=(c:Issuer)=>c.currency==='JPY'?tr('十亿日元','JPY billions','十億円'):tr('十亿美元','USD billions','十億米ドル');
const period=(ttm:boolean)=>ttm?tr('近四季','Trailing 4Q','直近4四半期'):tr('单季','Quarter','四半期');
const sourceLabel=()=>tr('披露来源','Filings','開示資料');
function firstCompany(){
  const symbol=new URLSearchParams(location.search).get('company');
  return companies.find(c=>c.ticker===symbol)??companies[0];
}
function subscribe(update:()=>void){
  document.addEventListener('research-language-change',update);
  return ()=>document.removeEventListener('research-language-change',update);
}
function Logo({c}:{c:Issuer}){
  return <img width="22" height="22" alt="" src={researchPath('/cycle/logo-'+c.logo+'.png')}/>;
}
function FilingLink({c,date,full=false}:{c:Issuer,date:string,full?:boolean}){
  const f=c.reports[date];
  return <><a href={f.url} target="_blank" rel="noopener noreferrer" title={c.name+' · '+date+' · '+f.filed}>
    {f.form==='IR'?tr('业绩稿','Release','決算発表'):f.form} {full?f.filed:date}<ArrowUpRight size={13} aria-hidden/></a>
    {f.via&&<> <a href={f.via} target="_blank" rel="noopener noreferrer" title="CompaniesMarketCap.com">
      {tr('文件副本','Filing copy','開示写し')}<ArrowUpRight size={13} aria-hidden/></a></>}
  </>;
}
function Sources({c,row}:{c:Issuer,row:Point}){
  return <div className="fin-sources"><span>{tr('本期依据（报告期末）','Current sources by period end','当期の出所（期末日）')}</span>
    {row.refs.map(date=><FilingLink key={date} c={c} date={date}/>)}</div>;
}
function statusName(c:Issuer){
  if(c.check.status==='review')return tr('需复核','Needs review','要確認');
  if(c.check.status!=='ok')return tr('来源不可用','Unavailable','取得不可');
  if(c.check.updated===c.check.date)return tr('已更新','Updated','更新済み');
  return tr('已检查','Checked','確認済み');
}
function checkSource(c:Issuer){
  switch(c.check.source){
    case 'sec': return 'SEC EDGAR';
    case 'issuer': return tr('公司披露','Issuer releases','企業開示');
    case 'mirror': {
      const label=indexName(c.ticker,c.check.indexUrl);
      return label?<a href={c.check.indexUrl} target="_blank" rel="noopener noreferrer">{label}<ArrowUpRight size={12}/></a>
        :tr('申报索引','Filing index','開示索引');
    }
    default: return '—';
  }
}
function Collection({choose}:{choose:(c:Issuer)=>void}){
  const ok=companies.filter(c=>c.check.status==='ok').length;
  const updated=companies.filter(c=>c.check.updated===c.check.date).length;
  const date=companies.map(c=>c.check.date).sort().at(-1);
  return <details className="fin-details fin-log">
    <summary>
      <span className={ok===companies.length?'fin-ok':'fin-caution'}>{tr('财报检查','Disclosure checks','決算チェック')} {ok}/{companies.length}</span>
      <span>{date} · {tr('当日更新','Updated','当日更新')} {updated}</span>
      <span>{tr('逐家公司查看','View all checks','全社の状況')}</span>
    </summary>
    <p>{tr('检查日期按 UTC 记录。只有新报表通过校验才会更新金额。检查失败时保留上次数据。','Checks use UTC. Figures change only after a new report passes validation. A failed check keeps the previous figures.','確認日はUTC基準です。新しい開示の検証後に金額を更新します。取得できなかった場合は以前の数値を維持します。')}</p>
    <div className="fin-scroll" tabIndex={0}>
      <table><thead><tr><th>{tr('公司','Company','企業')}</th><th>{tr('已收录期末','Period on file','収録期末')}</th>
        <th>{tr('文件与披露日','Report and date','資料と開示日')}</th><th>{tr('检查渠道','Checked via','確認先')}</th>
        <th>{tr('最近检查','Last check','最終確認')}</th><th>{tr('结果','Result','結果')}</th><th>{tr('上次成功','Last success','最終成功日')}</th>
      </tr></thead>
        <tbody>{[...companies].sort((a,b)=>Number(a.check.status==='ok')-Number(b.check.status==='ok')).map(c=>
          <tr key={c.ticker}>
            <th scope="row"><button className="fin-company" onClick={e=>{e.currentTarget.closest('details')?.removeAttribute('open');choose(c)}}><Logo c={c}/>{c.ticker}</button></th>
            <td>{c.balance.asOf}</td><td><FilingLink c={c} date={c.balance.asOf} full/></td><td>{checkSource(c)}</td>
            <td>{c.check.date}</td><td className={c.check.status==='ok'?'fin-ok':'fin-caution'}>{statusName(c)}</td>
            <td>{c.check.lastSuccess??'—'}</td>
          </tr>)}</tbody>
      </table>
    </div>
  </details>;
}
function CoverageNote({c}:{c:Issuer}){
  const special:Record<string,string>={
    SFTBY:tr('软银集团采用日元和日本财年标记，资本开支含无形资产及相关预付款。','SoftBank Group reports in yen. Fiscal years start in April. CapEx includes intangible assets and related advances.','ソフトバンクグループは日本円と4月開始の会計年度を使用。設備投資には無形資産と関連前払金を含みます。'),
    NBIS:tr('采用持续经营业务，资本开支含无形资产。','Continuing operations. CapEx includes intangible assets.','継続事業を使用。設備投資には無形資産を含みます。'),
    IREN:tr('资本开支合计固定资产购置与单列的计算机硬件付款，含硬件预付款。','CapEx includes PP&E plus separately reported computer hardware payments and advances.','設備投資は有形固定資産の取得と、別掲のコンピューター機器への支払額・前払金を合算しています。'),
    EQIX:tr('资本开支包括房地产和其他固定资产的现金采购。','CapEx includes real estate and other PP&E purchases.','設備投資には不動産とその他有形固定資産の取得を含みます。'),
    DLR:tr('资本开支采用房地产改良支出，不含收购。未分列流动资产和流动负债，不计算流动比率。','CapEx covers real estate improvements. Acquisitions are excluded. The unclassified balance sheet does not support a current ratio.','設備投資は不動産の改良支出で、買収を除きます。流動・固定の区分がないため流動比率は算出しません。'),
    NVDA:tr('资本开支包含购置无形资产的现金支出。','CapEx includes intangible asset purchases.','設備投資には無形資産の取得を含みます。'),
    SPCX:tr('上市前历史数据取自招股材料及后续财报比较列。','Pre-IPO history uses offering documents and later comparative figures.','上場前のデータは募集資料とその後の比較欄に基づきます。')
  };
  return special[c.ticker]?<p className="fin-scope">{special[c.ticker]}</p>:null;
}

const colors={ocf:'#264f80',capex:'#92bfe0',fcf:'#c13228'};
function Trend({c,rows}:{c:Issuer,rows:Point[]}){
  const labels=names();
  const config=Object.fromEntries(Object.entries(colors).map(([key,color])=>[key,{color,label:labels[key as keyof typeof colors]}]));
  return <>
    <div className="fin-legend">{(Object.keys(colors) as (keyof typeof colors)[]).map(k=>
      <span key={k}><i style={{background:colors[k]}}/>{labels[k]}</span>)}</div>
    <ChartContainer config={config} style={{width:'100%',height:260,aspectRatio:'auto'}}>
      <ComposedChart data={rows.slice(-12)} accessibilityLayer margin={{top:10,left:0,right:12,bottom:0}} barGap={2}>
        <CartesianGrid vertical={false} stroke="#e3e7eb"/>
        <XAxis dataKey="end" tickFormatter={v=>v.slice(2,7).replace('-','/')} tickLine={false} axisLine={false} minTickGap={18} tickMargin={9}/>
        <YAxis width={44} tickFormatter={v=>String(v/1000)} tickLine={false} axisLine={false}/>
        <ReferenceLine y={0} stroke="#86929d"/>
        <Tooltip cursor={{fill:'#64748b10'}} content={({active,payload})=>{
          const r=payload?.[0]?.payload as Point;
          if(!active||!r)return null;
          return <div className="fin-tooltip"><b>{r.end} · {fiscal(r.end,c.yearEnd,c.ticker)}</b>
            {(['ocf','capex','fcf','spend'] as const).map(k=><div key={k}><span>{labels[k]}</span><b>{k==='spend'?percent(r[k]):money(r[k])}</b></div>)}</div>
        }}/>
        {(['ocf','capex'] as const).map(k=><Bar key={k} dataKey={k} name={labels[k]} fill={colors[k]} radius={[3,3,0,0]} maxBarSize={32} isAnimationActive={false}/>)}
        <Line type="linear" dataKey="fcf" name={labels.fcf} stroke={colors.fcf} strokeWidth={2.5} dot={{r:3,fill:'#fff',strokeWidth:2}} isAnimationActive={false}/>
      </ComposedChart>
    </ChartContainer>
  </>;
}
function CashStress({c,r}:{c:Issuer,r:Point}){
  const [shock,set]=useState(20);
  const adjusted=cashScenario(r,shock);
  return <div className="fin-stress">
    <div className="fin-row"><h3>{tr('现金流压力测试','Cash flow sensitivity','営業CFの感応度')}</h3>
      <button className="fin-reset" onClick={()=>set(20)} aria-label={tr('恢复至 20%','Reset to 20%','20% に戻す')}><RotateCcw size={15}/></button></div>
    <label htmlFor="ocf-shock">{tr('经营现金流下降','Decline in OCF','営業CFの減少率')} <strong>{shock}%</strong></label>
    <input type="range" id="ocf-shock" min="0" max="50" step="5" value={shock} onChange={e=>set(+e.target.value)}/>
    <div className="fin-scale"><span>0%</span><span>50%</span></div>
    <span>{tr('情景自由现金流','Scenario FCF','想定フリーCF')} · {units(c)}</span>
    <output htmlFor="ocf-shock" className={adjusted<0?'fin-negative':''}>{money(adjusted)}</output>
    <p>{tr('固定现金资本开支，仅调整经营现金流。负值表示当期经营现金流不足以支付资本开支，不代表企业违约。',
      'Cash CapEx is held flat. Negative FCF means operating cash falls short of spending. It does not imply default.',
      '現金設備投資を固定し、営業CFのみを変動させます。マイナスは営業CFで投資を賄えないことを示し、債務不履行を意味しません。')}</p>
  </div>;
}
function History({c,rows,ttm}:{c:Issuer,rows:Point[],ttm:boolean}){
  const labels=names();
  return <details className="fin-details">
    <summary>{tr('查看逐期数据与原始文件','Period details and original filings','期間別データと原資料')} · {period(ttm)} ({rows.length})</summary>
    <div className="fin-scroll" tabIndex={0}>
      <table><thead><tr><th>{tr('期末','Period end','期末')}</th>{Object.values(labels).map(x=><th key={x}>{x}</th>)}<th>{sourceLabel()}</th></tr></thead>
        <tbody>{[...rows].reverse().map(r=><tr key={r.end}><th scope="row">{r.end}<small>{fiscal(r.end,c.yearEnd,c.ticker)}</small></th>
          <td>{money(r.revenue)}</td><td>{money(r.ocf)}</td><td>{money(r.capex)}</td><td>{money(r.fcf)}</td><td>{percent(r.spend)}</td>
          <td>{percent(r.intensity)}</td><td>{percent(r.margin)}</td>
          <td>{r.refs.map(d=><div key={d}><FilingLink c={c} date={d}/></div>)}</td></tr>)}</tbody>
      </table>
    </div>
  </details>
}
function Bridge({c,r,prior}:{c:Issuer,r:Point,prior:Point}){
  const ocf=r.ocf-prior.ocf,capex=r.capex-prior.capex;
  const signed=(x:number)=>sign(x)+money(x);
  const direction=r.fcf>=0?
    tr('经营现金流覆盖资本开支后剩余','Operating cash remaining after CapEx','設備投資後の営業CF余剰'):
    tr('资本开支超出经营现金流','Spending above operating cash flow','営業CFを上回る設備投資額');
  return <div className="fin-bridge">
    <strong>{direction} {money(Math.abs(r.fcf))} {units(c)}</strong>
    <span>{tr('同比拆解','FCF change YoY','フリーCFの前年同期差')} · {tr('经营现金流贡献','OCF effect','営業CF要因')} {signed(ocf)}
      {' · '}{tr('资本开支贡献','CapEx effect','設備投資要因')} {signed(-capex)}</span>
  </div>;
}
function CashPanel({c,ttm}:{c:Issuer,ttm:boolean}){
  const rows=series(c,ttm),r=rows.at(-1)!,prior=yearAgo(rows,r);
  const labels=names();
  const b=c.balance;
  return <section className="fin-card">
    <div className="fin-row"><div><h2>{c.name} <small>{c.ticker}</small></h2>
      <p>{period(ttm)} · {tr('截至','Through','期末')} {r.end} · {fiscal(r.end,c.yearEnd,c.ticker)} · {units(c)}</p></div>
      <div className="fin-filed">{tr('披露日','Disclosed','開示日')} <FilingLink c={c} date={r.end} full/></div>
    </div>
    {c.check.status!=='ok'&&<p className="fin-alert" role="status">{c.check.date} · {statusName(c)} · {tr('保留上期已核实数据','Previous verified data retained','前回の確認済みデータを表示中')}</p>}
    {r.refs.some(ref=>c.reports[ref].via)&&<p className="fin-scope">{tr('部分 SEC 报表通过 CompaniesMarketCap.com 的文件副本读取，保留原始披露精度。','Some SEC statements use filing copies from CompaniesMarketCap.com at the original precision.','一部のSEC開示資料はCompaniesMarketCap.comの写しを使用し、元の開示精度を維持しています。')}</p>}
    <div className="fin-kpis">
      {(['ocf','capex','fcf','spend'] as const).map(k=>{
        const delta=prior&&prior[k]!==null&&r[k]!==null?r[k]-prior[k]:null;
        return <div key={k}><span>{labels[k]}</span>
          <strong className={k==='fcf'&&r.fcf<0?'fin-negative':''}>{k==='spend'?percent(r.spend):money(r[k])}</strong>
          <small>{delta===null?'—':tr('同比 ','YoY ','前年同期差 ')+sign(delta)+(k==='spend'?delta.toFixed(1)+tr(' 个百分点',' pp',' pt'):money(delta))}</small></div>
      })}
    </div>
    <div className="fin-grid">
      <div><Trend rows={rows} c={c}/></div><CashStress c={c} r={r}/>
    </div>
    {prior&&<Bridge c={c} r={r} prior={prior}/>}
    <div className="fin-balance">
      <span>{labels.revenue} <b>{money(r.revenue)}</b></span>
      <span>{labels.intensity} <b>{percent(r.intensity)}</b></span>
      <span>{labels.margin} <b>{percent(r.margin)}</b></span>
      <span>{tr('期末现金及等价物','Cash & equivalents','期末現金・同等物')} <b>{money(b.cash)}</b></span>
      <span>{tr('流动比率','Current ratio','流動比率')} <b>{b.currentAssets!==null&&b.currentLiabilities!==null?number(b.currentAssets/b.currentLiabilities)+'×':'—'}</b></span>
    </div>
    <Sources c={c} row={r}/>
    <CoverageNote c={c}/>
    <History c={c} rows={rows} ttm={ttm}/>
  </section>;
}

type Metric='ocf'|'capex'|'spend'|'fcf'|'margin'|'intensity';
function Peers({selected,ttm,choose}:{selected:Issuer,ttm:boolean,choose:(c:Issuer)=>void}){
  const labels=names();
  const [sort,setSort]=useState<{key:Metric,asc:boolean}>({key:'spend',asc:false});
  const peers=companies.map(c=>({c,r:series(c,ttm).at(-1)!})).sort((a,b)=>{
    if(['fcf','ocf','capex'].includes(sort.key)&&a.c.currency!==b.c.currency)return a.c.currency==='USD'?-1:1;
    const x=a.r[sort.key],y=b.r[sort.key];
    if(x===null||y===null)return Number(x===null)-Number(y===null);
    return (sort.asc?1:-1)*(x-y);
  });
  const keys:Metric[]=['spend','fcf','ocf','capex','intensity','margin'];
  return <section className="fin-card">
    <h2>{tr('同行对比','Peer comparison','企業比較')}</h2>
    <p>{period(ttm)} · {tr('金额单位为十亿，按原币分组排序。各公司财季截止日不同，点击公司查看明细。','Amounts are in billions, sorted within each currency. Quarter ends vary. Select a company for details.','金額は十億単位で通貨別に並べ替えます。各社の期末日は異なります。企業名で詳細を表示します。')}</p>
    <div className="fin-scroll" tabIndex={0}>
      <table><thead><tr><th>{tr('公司','Company','企業')}</th><th>{tr('期末','Period end','期末')}</th>
        <th>{tr('币种','Currency','通貨')}</th>{keys.map(k=><th key={k} aria-sort={k===sort.key?sort.asc?'ascending':'descending':'none'}><button
          onClick={()=>setSort({key:k,asc:sort.key===k?!sort.asc:false})}>{labels[k]}{k===sort.key&&(sort.asc?<ArrowUp size={14}/>:<ArrowDown size={14}/>)}</button></th>)}
      </tr></thead>
        <tbody>{peers.map(({c,r})=><tr key={c.ticker} data-selected={selected===c}><th scope="row">
          <button className="fin-company" onClick={()=>choose(c)}><Logo c={c}/>{c.name}</button>
        </th><td>{r.end}</td><td>{c.currency}</td>
          {keys.map(k=><td key={k} className={k==='fcf'&&r.fcf<0?'fin-negative':''}>
            {k==='spend'&&r.spend!==null&&<span className="fin-meter" aria-hidden><i style={{width:Math.min(100,r.spend/5)+'%'}}/></span>}
            {['ocf','fcf','capex'].includes(k)?money(r[k]!):percent(r[k])}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
    <p>{tr('比例超过 100% 表示现金资本开支高于同期经营现金流。经营现金流不为正时不计算该比例。','Above 100%, cash CapEx exceeds operating cash flow. No ratio is shown for nonpositive OCF.','100%を超えると現金設備投資が営業CFを上回ります。営業CFがゼロ以下の場合は比率を算出しません。')}</p>
  </section>;
}

function Debt({c}:{c:Issuer}){
  const d=c.maturity!,old=d.asOf!==c.balance.asOf;
  const [bps,setBps]=useState(100);
  const defaultBucket=d.amounts.findIndex((v,i)=>i<5&&v>0&&d.year+i>=Number(data.reviewed.slice(0,4)));
  const [index,setIndex]=useState(defaultBucket<0?0:defaultBucket);
  const cost=extraInterest(c,index,bps);
  const labels:Record<string,string>={
    longDebt:tr('长期债务本金','Long-term debt principal','長期債務元本'),
    notes:tr('票据本金','Notes principal','社債元本'),
    borrowings:tr('全部借款本金','All borrowings, principal','総借入元本'),
    totalDebt:tr('全部债务本金','Total debt principal','債務元本合計'),
    withInterest:tr('长期债务本息','Long-term principal and interest','長期債務の元利金')
  };
  const bucket=(i:number)=>i===5?tr('此后','Later','以降'):(d.calendar?'CY':'FY')+(d.year+i)+(i===0&&(d.calendar||!fiscal(d.asOf,c.yearEnd).endsWith('Q4'))?tr(' 剩余',' remaining',' 残り'):'');
  return <section className="fin-card">
    <div className="fin-row"><h2>{tr('债务到期分布','Debt maturities','債務の返済期日')} <small>{c.ticker}</small></h2>
      <div className="fin-filed">{tr('到期表截至','Schedule as of','返済予定の基準日')} <FilingLink c={c} date={d.asOf}/></div></div>
    <p>{labels[d.scope]} · {units(c)} · {d.calendar?tr('按自然年','Calendar years','暦年'):tr('财年结束月','Fiscal year ends in month','決算月')+' '+c.yearEnd} · {tr('披露合计','Reported total','開示合計')} {money(d.total)}</p>
    {old&&<p className="fin-alert">{tr('历史披露，仅反映当时的安排。后续融资和偿还未计入，不能当作当前余额。','Historical schedule. Later issues and repayments are excluded. These amounts are not current balances.','過去の年次報告に基づく予定表です。以後の調達・返済を反映しておらず、現在残高とは異なります。')} <FilingLink c={c} date={c.balance.asOf}/></p>}
    <div className="fin-grid">
      <div className="fin-wall">
        {d.amounts.map((amount,i)=>{
          const body=<><span>{bucket(i)}</span><i><i style={{width:amount/Math.max(...d.amounts)*100+'%'}}/></i><b>{money(amount)}</b></>;
          return cost!==null&&i<5?<button key={i} aria-pressed={i===index} onClick={()=>setIndex(i)}>{body}</button>:<div key={i}>{body}</div>;
        })}
      </div>
      {cost===null?<div className="fin-stress"><h3>{tr('本息合并披露','Principal and interest combined','元利金の合算開示')}</h3>
        <p>{tr('亚马逊的本表包含利息。无法直接用本息总额计算再融资新增利息，因此不提供该情景。','Amazon includes interest in this schedule. A principal-only refinancing calculation is unavailable.','Amazonの開示額には利息が含まれるため、元本を用いた借換試算は行いません。')}</p></div>:
      <div className="fin-stress">
        <h3>{tr('再融资利息试算','Refinancing sensitivity','借換金利の試算')}</h3>
        <label htmlFor="rate-shock">{tr('融资成本上升','Rate increase','金利上昇幅')} <strong>+{bps} bp</strong></label>
        <input type="range" id="rate-shock" min="0" max="500" step="25" value={bps} onChange={e=>setBps(+e.target.value)}/>
        <div className="fin-scale"><span>0 bp</span><span>500 bp</span></div>
        <span>{bucket(index)} · {tr('年增利息（百万美元）','Added annual interest ($m)','年間追加利息（百万米ドル）')}</span>
        <output htmlFor="rate-shock">{number(cost)}</output>
        <p>{tr('点击年份切换。假定该档本金全部续借一年，新增利息 = 本金 × 基点 ÷ 10,000。仅作情景测算。','Select a fiscal year. Assume all principal rolls over for one year. Added interest = principal × bp ÷ 10,000. Illustrative only.','年度を選択。対象元本を全額1年間借り換える仮定です。追加利息＝元本 × bp ÷ 10,000。')}</p>
      </div>}
    </div>
    <p>{tr('各档按文件期末划分，已过去的年份保留作历史参考。末档汇总多个年度，不能直接与单年比较。','Buckets follow the filing date’s schedule, including elapsed periods. The last bucket spans multiple years.','開示時点の区分で過去分も含みます。最終区分は複数年度の合算です。')}</p>
  </section>;
}

function App(){
  useSyncExternalStore(subscribe,getLanguage);
  const [c,setCompany]=useState(firstCompany),[ttm,setTTM]=useState(true);
  function select(next:Issuer){
    setCompany(next);
    // The standalone panel may be embedded by an unrelated origin.
    if(window.parent!==window&&!window.frameElement)return;
    const target=window.parent;
    const url=new URL(target.location.href);
    url.searchParams.set('company',next.ticker);
    target.history.replaceState(target.history.state,'',url);
  }
  function choose(next:Issuer){
    select(next);
    window.scrollTo(0,0);
    document.getElementById('pick-'+next.ticker)?.focus({preventScroll:true});
  }
  return <>
    <div className="fin-row fin-head">
      <div><h1>{tr('资本开支与融资压力','Capital spending & debt','設備投資と資金調達')}</h1>
        <p>{tr('经营现金流能否覆盖资本开支？按集团合并口径比较，包含非 AI 业务。','Does operating cash flow cover investment? Consolidated figures include non-AI businesses.','設備投資を営業CFで賄えるか。AI以外の事業も含む連結ベースです。')}</p>
      </div>
      <div className="fin-tools"><a href={downloadURL} download={'cash-flows-'+data.reviewed+'.csv'}><Download size={15}/>{tr('导出全部现金流','Export all cash flows','全社CF出力')} CSV</a>
        <small>{tr('数据版本','Data version','データ版')} · {data.reviewed}</small></div>
    </div>
    <Collection choose={choose}/>
    <div className="fin-row fin-filters">
      <div role="group" aria-label={tr('选择公司','Select company','企業選択')} className="fin-issuers">
        {companies.map(item=><button className="fin-company" key={item.ticker} id={'pick-'+item.ticker} aria-pressed={c===item}
          title={item.name+' · '+statusName(item)} data-status={item.check.status} onClick={()=>select(item)}><Logo c={item}/>{item.ticker}</button>)}
      </div>
      <div role="group" aria-label={tr('统计周期','Reporting window','集計期間')} className="fin-period">
        {[true,false].map(v=><button key={String(v)} onClick={()=>setTTM(v)} aria-pressed={ttm===v}>{period(v)}</button>)}
      </div>
    </div>
    <CashPanel c={c} ttm={ttm}/>
    <Peers selected={c} ttm={ttm} choose={choose}/>
    {c.maturity?<Debt key={c.ticker} c={c}/>:<p className="fin-missing">{tr('尚未核实该公司的分年到期表，不做再融资试算。','No verified year-by-year debt schedule is available for this issuer. Refinancing estimates are omitted.','年度別の返済予定が未確認のため、借換試算は表示しません。')}</p>}
    <details className="fin-details">
      <summary>{tr('计算口径与数据边界','Definitions and limitations','定義と留意事項')}</summary>
      <p>{tr('数据来自 SEC 文件、公司业绩稿及官方财报。用同一财年内相邻累计数相减计算单季，近四季只合计连续四季。金额同比为本期与上年同期之差。页面按十亿、CSV 按百万列示，币种见各公司标记。债务到期表单独核验，保留各自的披露日期。',
        'Sources include SEC filings and issuer reports. Quarterly flows use adjacent fiscal YTD differences. Trailing totals require four consecutive quarters. YoY amounts are absolute differences. Figures are in billions on screen and millions in CSV, in each issuer’s currency. Debt schedules are verified separately and retain their original dates.',
        'SEC提出資料と各社の決算発表を使用。年度累計の差分から四半期を算出し、連続4期のみを合計します。前年同期との差は金額で表示。画面は十億、CSVは百万単位で、各社の通貨を併記します。返済予定表は別途確認し、開示時点の日付を維持します。')}</p>
      <p>{tr('自由现金流 = 经营现金流 − 现金资本开支。资本开支取现金流量表购建固定资产或资本支出行，按正数列示。亚马逊不抵扣处置及激励回款，Meta 不额外扣除融资租赁本金，CoreWeave 含资本化自用软件。与公司自定义自由现金流可能不同。',
        'FCF = operating cash flow minus cash CapEx. Spending is the positive outflow on the PP&E or capital expenditure line. Amazon sales and incentives are not netted. Meta lease principal is excluded. CoreWeave includes capitalized internal-use software. Issuer FCF may differ.',
        'フリーCF＝営業CF−現金設備投資。固定資産取得等の支出を正数で表示。Amazonは売却収入・奨励金を相殺せず、Metaはリース元本を含めず、CoreWeaveは自社利用ソフトの資産計上分を含みます。各社の定義と異なる場合があります。')}</p>
      <p>{tr('流动比率 = 期末流动资产 ÷ 流动负债。自由现金流率 = 自由现金流 ÷ 营业收入。各期使用收录文件的原始值或比较列，可能有舍入差异。历史比较列不代表当时已知数据，不能直接用于回测。情景计算不影响原站风险评分。',
        'Current ratio = current assets / current liabilities. FCF margin = FCF / revenue. Historical comparisons can use later comparative columns and may include rounding. Not point-in-time backtest data. Scenarios do not affect risk scores.',
        '流動比率＝流動資産÷流動負債。フリーCF率＝フリーCF÷売上高。後日開示された比較数値や丸め差を含むため、そのままバックテストに使えません。試算はリスク評価に影響しません。')}</p>
    </details>
    <div className="fin-links"><a href={researchPath('/cycle/#cloud-credit')}>{tr('云厂商信用','Cloud credit','クラウド企業の信用')} →</a>
      <a href={researchPath('/#watchlist')}>{tr('CDS 监测名单','CDS watchlist','CDS一覧')} →</a></div>
  </>;
}
export function mountFinancials(host:HTMLElement){
  createRoot(host).render(<App/>);
}
