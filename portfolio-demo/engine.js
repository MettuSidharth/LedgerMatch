/* LedgerMatch browser adapter. Same deterministic decision policy as the verified
   Python engine. Exact integer paise and bounded Hopcroft-Karp/alternating SCC.
   No network, account access, persistence, or settlement. Max 24 rows each. */
(function(global){
'use strict';
const MAX_ROWS=24, MAX_REASON_CANDIDATES=8;
const WHITESPACE=/[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/gu;
const trim=s=>s.replace(/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/gu,'');
const norm=s=>Array.from(trim(s).replace(WHITESPACE,' ')).map(c=>global.LEDGER_CASEFOLD?.[c]??c.toLowerCase()).join('');
const field=(row,k,optional=false)=>{const v=row?.[k];if(typeof v!=='string'||Array.from(v).length>100||(!optional&&!trim(v))) throw Error(k+' must be '+(optional?'a':'a non-empty')+' string (max 100 characters)');return trim(v)};
const money=v=>{if(!/^[0-9]+(?:\.[0-9]{1,2})?$/.test(v))throw Error('amount must be a positive decimal with at most two places');const [w,f='']=v.split('.');if(w.length>12)throw Error('amount exceeds 12 whole-number digits');const n=BigInt(w)*100n+BigInt(f.padEnd(2,'0'));if(n<=0n)throw Error('amount must be greater than zero');return n};
const iso=v=>{if(!/^\d{4}-\d{2}-\d{2}$/.test(v))throw Error('date must use YYYY-MM-DD');const [y,m,d]=v.split('-').map(Number);let leap=y%4===0&&(y%100!==0||y%400===0);if(y<1||m<1||m>12||d<1||d>[31,leap?29:28,31,30,31,30,31,31,30,31,30,31][m-1])throw Error('invalid calendar date');return v};
const fmoney=n=>String(n/100n)+'.'+String(n%100n).padStart(2,'0');
const seq=(a,b)=>{const x=Array.from(a,c=>c.codePointAt(0)),y=Array.from(b,c=>c.codePointAt(0));for(let i=0;i<Math.min(x.length,y.length);i++)if(x[i]!==y[i])return x[i]-y[i];return x.length-y.length};
const key=(customer,amount)=>JSON.stringify([norm(customer),String(amount)]);
const add=(map,k,v)=>{if(!map.has(k))map.set(k,[]);map.get(k).push(v)};
const sameRow=(a,b)=>Object.keys(a).every(k=>a[k]===b[k]);
function parse(payload){
 if(!payload||typeof payload!=='object'||!Array.isArray(payload.invoices)||!Array.isArray(payload.payments))throw Error('expected invoice and payment lists');
 if(payload.invoices.length>MAX_ROWS||payload.payments.length>MAX_ROWS)throw Error('demo supports at most 24 invoices and 24 payments');
 const invoices=payload.invoices.map((row,i)=>{try{if(!row||typeof row!=='object'||Array.isArray(row))throw Error('expected row object');return {invoice_id:field(row,'invoice_id'),customer:field(row,'customer'),invoice_date:iso(field(row,'invoice_date')),amount:money(field(row,'amount'))}}catch(e){throw Error('Invoice row '+(i+1)+': '+e.message)}});
 const payments=payload.payments.map((row,i)=>{try{if(!row||typeof row!=='object'||Array.isArray(row))throw Error('expected row object');return {payment_id:field(row,'payment_id'),reference:field(row,'reference',true),customer:field(row,'customer'),payment_date:iso(field(row,'payment_date')),amount:money(field(row,'amount'))}}catch(e){throw Error('Payment row '+(i+1)+': '+e.message)}});
 return {invoices,payments};
}
function maximumMatching(edges){
 const adj=new Map([...edges].map(([u,vs])=>[u,[...new Set(vs)].sort(seq)]));
 const ml=new Map(),mr=new Map();
 while(true){
  const roots=[...adj.keys()].filter(u=>!ml.has(u)),dist=new Map(roots.map(u=>[u,0])),q=[...roots];let shortest=Infinity;
  for(let k=0;k<q.length;k++){let u=q[k];if(dist.get(u)>=shortest)continue;for(const v of adj.get(u)){if(!mr.has(v))shortest=Math.min(shortest,dist.get(u)+1);else {const owner=mr.get(v);if(!dist.has(owner)){dist.set(owner,dist.get(u)+1);q.push(owner)}}}}
  if(shortest===Infinity)break;
  const next=new Map([...adj.keys()].map(u=>[u,0]));
  function dfs(u){const vs=adj.get(u);for(let i=next.get(u);i<vs.length;i++){const v=vs[i];next.set(u,i+1);if(!mr.has(v)){if(dist.get(u)+1!==shortest)continue;ml.set(u,v);mr.set(v,u);return true}
   const owner=mr.get(v);if(dist.get(owner)===dist.get(u)+1&&dist.get(owner)<shortest&&dfs(owner)){ml.set(u,v);mr.set(v,u);return true}}
   dist.delete(u);return false}
  for(const u of roots)if(!ml.has(u)&&dist.has(u))dfs(u);
 }
 return ml;
}
function forcedMatching(edges){
 const chosen=maximumMatching(edges),left=new Set(edges.keys()),right=new Set([...edges.values()].flat());
 const nodes=[...[...left].map(i=>'L:'+i),...[...right].map(r=>'R:'+r)],out=new Map(nodes.map(n=>[n,[]])),rev=new Map(nodes.map(n=>[n,[]]));
 for(const [l,rs] of edges)for(const r of rs){const a='L:'+l,b='R:'+r,[u,v]=chosen.get(l)===r?[b,a]:[a,b];out.get(u).push(v);rev.get(v).push(u)}
 function reachable(starts,g){const s=new Set(starts),q=[...s];for(let k=0;k<q.length;k++)for(const v of g.get(q[k]))if(!s.has(v)){s.add(v);q.push(v)}return s}
 const freeL=[...left].filter(l=>!chosen.has(l)).map(l=>'L:'+l),usedR=new Set(chosen.values()),freeR=[...right].filter(r=>!usedR.has(r)).map(r=>'R:'+r);
 const fromL=reachable(freeL,out),toR=reachable(freeR,rev),seen=new Set(),order=[];
 function visit(u){seen.add(u);for(const v of out.get(u))if(!seen.has(v))visit(v);order.push(u)}
 for(const n of nodes)if(!seen.has(n))visit(n);
 const comp=new Map();
 function assign(u,r){comp.set(u,r);for(const v of rev.get(u))if(!comp.has(v))assign(v,r)}
 for(const n of order.reverse())if(!comp.has(n))assign(n,n);
 return new Map([...chosen].filter(([l,r])=>{const a='L:'+l,b='R:'+r;return comp.get(a)!==comp.get(b)&&!fromL.has(b)&&!toR.has(a)}));
}
function reconcile(invoices,payments,strategy){
 const byInvoice=new Map(invoices.map(i=>[i.invoice_id,i]));if(byInvoice.size!==invoices.length)throw Error('duplicate invoice IDs');
 const byPayment=new Map();payments.forEach((p,i)=>add(byPayment,p.payment_id,i));
 const decisions=new Map(),matched=new Set(),reserved=new Set();
 function decide(i,status,invoice_id='',reason=''){decisions.set(i,{row:i,payment_id:payments[i].payment_id,status,invoice_id,proposed:status.startsWith('matched_')?invoice_id:null,reason,verdict:null})}
 for(const list of byPayment.values())if(list.length>1){if(list.every(i=>sameRow(payments[i],payments[list[0]]))){for(const i of list.slice(1))decide(i,'duplicate','','identical payment ID and fields; excluded from matching')}else{for(const i of list){decide(i,'conflicting_id','','same payment ID appears with different fields');if(byInvoice.has(payments[i].reference))reserved.add(payments[i].reference)}}}
 const explicit=new Map();
 payments.forEach((p,i)=>{if(decisions.has(i)||!p.reference)return;const inv=byInvoice.get(p.reference);
  if(!inv)decide(i,'unknown_reference','','reference does not identify an invoice');
  else if(norm(inv.customer)!==norm(p.customer))decide(i,'customer_mismatch',inv.invoice_id,'reference customer does not match');
  else if(p.payment_date<inv.invoice_date)decide(i,'date_mismatch',inv.invoice_id,'payment precedes invoice');
  else if(p.amount!==inv.amount)decide(i,'amount_mismatch',inv.invoice_id,'reference amount differs from invoice');
  else add(explicit,inv.invoice_id,i)
 });
 for(const [id,list] of explicit){if(list.length>1||reserved.has(id)){reserved.add(id);for(const i of list)decide(i,'competing_payment',id,'multiple or conflicted referenced payments')}else{decide(list[0],'matched_reference',id,'reference, customer, date and amount agree');matched.add(id)}}
 const lookup=new Map();for(const inv of invoices)if(!matched.has(inv.invoice_id)&&!reserved.has(inv.invoice_id))add(lookup,key(inv.customer,inv.amount),inv);
 for(const bucket of lookup.values())bucket.sort((a,b)=>seq(a.invoice_date,b.invoice_date)||seq(a.invoice_id,b.invoice_id));
 const groups=new Map();payments.forEach((p,i)=>{if(decisions.has(i))return;const k=key(p.customer,p.amount),bucket=lookup.get(k)||[];let lo=0,hi=bucket.length;while(lo<hi){const mid=(lo+hi)>>1;if(bucket[mid].invoice_date<=p.payment_date)lo=mid+1;else hi=mid}if(lo===0)decide(i,'unmatched','','no eligible unpaid invoice with the same customer and amount');else add(groups,k,[i,lo])});
 function sample(bucket,count){const ids=bucket.slice(0,Math.min(count,MAX_REASON_CANDIDATES)).map(x=>x.invoice_id).sort(seq).join(', ');return count<=MAX_REASON_CANDIDATES?ids:ids+' … ('+count+' eligible total)'}
 for(const [k,group] of groups){const bucket=lookup.get(k);if(strategy==='graph'){
   const edges=new Map(group.map(([i,count])=>[i,bucket.slice(0,count).map(x=>x.invoice_id)])),forced=forcedMatching(edges);
   for(const [i,count] of group){if(forced.has(i)){const id=forced.get(i);decide(i,'matched_graph',id,'edge occurs in every maximum-cardinality assignment under candidate rules');matched.add(id)}else decide(i,count>1?'ambiguous':'competing_payment','','not uniquely forced by the candidate graph: '+sample(bucket,count))}
  }else for(const [i,count] of group){if(count>1)decide(i,'ambiguous','','multiple eligible invoices: '+sample(bucket,count));else if(group.length!==1)decide(i,'competing_payment',bucket[0].invoice_id,'invoice is a candidate for multiple payments');else{decide(i,'matched_inferred',bucket[0].invoice_id,'unique customer, exact amount and eligible date');matched.add(bucket[0].invoice_id)}}}
 const ordered=payments.map((_,i)=>decisions.get(i)),sum=(items,get)=>items.reduce((s,x)=>s+get(x),0n),isMatch=d=>d.status.startsWith('matched_');
 const matches=ordered.filter(isMatch),dup=ordered.filter(d=>d.status==='duplicate'),review=ordered.filter(d=>!isMatch(d)&&d.status!=='duplicate');
 const matchedAmount=sum(matches,d=>payments[d.row].amount),duplicateAmount=sum(dup,d=>payments[d.row].amount),reviewAmount=sum(review,d=>payments[d.row].amount),rawAmount=sum(payments,p=>p.amount),invoiceTotal=sum(invoices,i=>i.amount),outstanding=sum(invoices.filter(i=>!matched.has(i.invoice_id)),i=>i.amount);
 if(rawAmount!==matchedAmount+duplicateAmount+reviewAmount||invoiceTotal!==matchedAmount+outstanding)throw Error('reconciliation identity failed');
 return {summary:{strategy,currency:'INR',invoices:invoices.length,payment_rows:payments.length,matched_invoices:matched.size,outstanding_invoices:invoices.length-matched.size,review_rows:review.length,duplicate_rows:dup.length,raw_payment_total:fmoney(rawAmount),matched_total:fmoney(matchedAmount),review_total:fmoney(reviewAmount),duplicate_total:fmoney(duplicateAmount),invoice_total:fmoney(invoiceTotal),outstanding_total:fmoney(outstanding)},decisions:ordered};
}
function runDemo(payload,presets){
 const {invoices,payments}=parse(payload),strategies={strict:reconcile(invoices,payments,'strict'),graph:reconcile(invoices,payments,'graph')};
 const p=presets?.[payload.preset];
 const exactRows=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((r,i)=>Object.keys(r).length===Object.keys(b[i]).length&&sameRow(r,b[i]));
 const truth_known=!!p&&exactRows(payload.invoices,p.invoices)&&exactRows(payload.payments,p.payments),truth=truth_known?p.truth:null;
 const byId=new Map(invoices.map(i=>[i.invoice_id,i])),blocked=new Set();
 strategies.strict.decisions.forEach((d,i)=>{if(d.status==='matched_reference'||(payments[i].reference&&d.status==='competing_payment'))blocked.add(d.invoice_id);else if(d.status==='conflicting_id')blocked.add(payments[i].reference)});
 const edges=[];
 payments.forEach((p,row)=>{const d=strategies.strict.decisions[row];if(['duplicate','conflicting_id'].includes(d.status))return;for(const inv of p.reference?[byId.get(p.reference)]:invoices){if(!inv)continue;const valid=norm(inv.customer)===norm(p.customer)&&inv.amount===p.amount&&inv.invoice_date<=p.payment_date;
 if(p.reference)edges.push({payment_row:row,invoice_id:inv.invoice_id,kind:valid?'reference':'rejected_reference'});else if(valid&&!blocked.has(inv.invoice_id))edges.push({payment_row:row,invoice_id:inv.invoice_id,kind:'inferred'})}});
 for(const result of Object.values(strategies)){const scores=truth_known?{correct_links:0,wrong_links:0,held_true_links:0,held_no_full_link:0}:null;
 for(const d of result.decisions)if(truth_known){d.verdict=d.proposed?(d.proposed===truth[d.row]?'correct_links':'wrong_links'):(truth[d.row]?'held_true_links':'held_no_full_link');scores[d.verdict]++}result.scores=scores}
 return {edges,truth_known,truth,strategies};
}
global.LedgerEngine={runDemo,maximumMatching,forcedMatching};
if(typeof module!=='undefined'&&module.exports)module.exports=global.LedgerEngine;
})(typeof window!=='undefined'?window:globalThis);
