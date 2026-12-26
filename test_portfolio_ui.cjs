/* Component-level unit test of inline script with mocked DOM objects.
   Not a real browser, layout test or visual QA. */
const assert=require("assert/strict"),fs=require("fs"),vm=require("vm");
require("./portfolio-demo/presets.js");
const LedgerEngine=require("./portfolio-demo/engine.js");
class El{
 constructor(tag="div"){this.tagName=tag;this.children=[];this.listeners={};this.dataset={};this.style={};this.attributes={};this._txt="";this._class=new Set();this.classList={
 add:(...k)=>k.forEach(x=>this._class.add(x)),remove:(...k)=>k.forEach(x=>this._class.delete(x)),contains:k=>this._class.has(k),toggle:(k,v)=>{const on=v===undefined?!this._class.has(k):v;if(on)this._class.add(k);else this._class.delete(k);return on;}
 };}
 set textContent(v){this.children=[];this._txt=String(v)} get textContent(){return this._txt+this.children.map(x=>x.textContent).join("")}
 set className(v){this._class=new Set(v.split(" ").filter(Boolean))}get className(){return [...this._class].join(" ")}
 append(...els){this.children.push(...els)}
 replaceChildren(...els){this.children=els;this._txt=""}
 setAttribute(k,v){this.attributes[k]=String(v)}
 removeAttribute(k){delete this.attributes[k]}
 addEventListener(event,fn){(this.listeners[event]??=[]).push(fn)}
 dispatch(event){for(const fn of this.listeners[event]||[])fn({target:this,preventDefault:()=>{}})}
}
const byId=new Map(), get=id=>{if(!byId.has(id))byId.set(id,new El());return byId.get(id)};
for(const k of ["results","graph-section","decision-section","previous-run-note","error"])get(k).classList.add("hidden");
const steps=[new El(),new El(),new El()],strategies=[new El("button"),new El("button")];strategies[0].dataset.strategy="strict";strategies[1].dataset.strategy="graph";
const document={getElementById:get,createElement:t=>new El(t),createElementNS:(ns,t)=>new El(t),querySelectorAll:s=>s===".steps .step"?steps:strategies};
const html=fs.readFileSync("portfolio-demo/index.html","utf8");
const script=Array.from(html.matchAll(/<script>([\s\S]*?)<\/script>/g)).at(-1)[1];
vm.runInNewContext(script,{document,LedgerEngine,LEDGER_PRESETS:global.LEDGER_PRESETS,setTimeout,clearTimeout,console,Intl,Number,JSON});
const sleep=()=>new Promise(r=>setTimeout(r,520));
function counts(){return get("comparison").children.map(card=>card.children[1].children.map(tile=>Number(tile.children[0].textContent)))}
const row=(kind,n)=>get(kind+"-body").children[n];
const edit=(kind,n,i,v)=>{const input=row(kind,n).children[i].children[0];input.value=v;input.dispatch("input");}
function assertCounts(want){assert.deepEqual(counts(),want)}
(async()=>{
 assertCounts([[0,3,0],[3,0,0]]);
 row("invoice",2).children[4].children[0].dispatch("click"); // remove I3
 edit("invoice",1,1,"T Cafe");edit("invoice",1,2,"2026-12-01");edit("invoice",1,3,"3000.00");
 assert(get("results").classList.contains("stale"));assert(!get("previous-run-note").classList.contains("hidden"));
 await sleep();assertCounts([[0,3,0],[0,3,0]]);
 assert.match(get("insight").textContent,/3 payments compete for invoice I1/);
 assert.match(get("comparison").textContent,/3 competing payment/);
 assert.match(get("truth-info").textContent,/Custom input/);
 assert.match(get("state").textContent,/current 2 invoices and 3 payments/);
 edit("payment",1,2,"T Cafe");edit("payment",1,4,"3000.00");await sleep();assertCounts([[1,2,0],[1,2,0]]);
 edit("payment",0,1,"I1");await sleep();assertCounts([[2,1,0],[2,1,0]]);
 edit("payment",0,4,"bad");await sleep();assert(get("results").classList.contains("hidden"));assert.match(get("error").textContent,/positive decimal/);assert.match(get("state").textContent,/No current result/);
 edit("payment",0,4,"100.00");await sleep();assertCounts([[2,1,0],[2,1,0]]);assert(!get("results").classList.contains("hidden"));
 get("reset").dispatch("click");assertCounts([[0,3,0],[3,0,0]]);assert.match(get("truth-info").textContent,/Unchanged synthetic preset/);
 get("preset").value="exceptions";get("preset").dispatch("change");assertCounts([[1,3,1],[1,3,1]]);
 console.log("PASS: initial chain, exact screenshot input events, live recalculation, 1/2/0 then 2/1/0, invalid input hides stale results, correction, reset, duplicate preset, specific review explanation.");
})().catch(e=>{console.error(e);process.exitCode=1});
