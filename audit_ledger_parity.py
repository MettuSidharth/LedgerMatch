"""Deterministic cross-language audit of exact portfolio engine and repo demo.
All input synthetic. Not a novel accuracy benchmark.
"""
from copy import deepcopy
import json, random, subprocess, time
from pathlib import Path
from collections import Counter
from demo_server import PRESETS, run_demo, iv, pay
from stress_benchmark import generate, dense
from ledgermatch import reconcile
ROOT=Path(__file__).resolve().parent
def payload(invs,pays):
 return {'invoices':[dict(invoice_id=i.invoice_id,customer=i.customer,invoice_date=i.invoice_date.isoformat(),amount=str(i.amount)) for i in invs],
         'payments':[dict(payment_id=p.payment_id,customer=p.customer,payment_date=p.payment_date.isoformat(),amount=str(p.amount),reference=p.reference) for p in pays]}
cases={}
def add(name,invoices,payments,preset=None):
 cases[name]={"invoices":invoices,"payments":payments,**({"preset":preset} if preset else {})}
for name,p in PRESETS.items():add(name,p["invoices"],p["payments"],name)
base={'invoices':[iv("I1"),iv("I2","3000.00",customer="T Cafe")],'payments':[pay("P1",day="2026-12-01"),pay("P2",day="2026-12-02"),pay("P3",day="2026-12-03")]}
cases["screenshot"]=base
unique=deepcopy(base); unique["payments"][1].update(customer="T Cafe",amount="3000.00");cases["screenshot_unique"]=unique
explicit=deepcopy(unique);explicit["payments"][0]["reference"]="I1";cases["screenshot_explicit"]=explicit
cases["exact_max_money"]={"invoices":[iv("I1","999999999999.99")],"payments":[pay("P1","999999999999.99")]}
cases["large_total"]=dict(invoices=[iv(str(i), "999999999999.99",customer=f"Company {i}") for i in range(24)],payments=[pay(str(i),"999999999999.99",customer=f"Company {i}") for i in range(24)])
cases["empty"]={"invoices":[],"payments":[]}
cases["empty_invoices"]={"invoices":[],"payments":[pay("P1"),pay("P2")]}
cases["empty_payments"]={"invoices":[iv("I1"),iv("I2")],"payments":[]}
for key,value in (("amount","0"),("amount","1.001"),("amount","-9"),("amount","1e4"),("amount","1000000000000.00"),("amount","Infinity"),("payment_date","2026-02-29"),("payment_date","2026-11-31"),("payment_date","0000-01-01"),("payment_id"," "),("payment_id","x"*101),("reference",None)):
 bad=deepcopy(base);bad["payments"][0][key]=value;cases[f"invalid_{key}_{value}"]=bad
cases["limit_exceeded"]={"invoices":[iv(f"I{i}") for i in range(25)],"payments":[]}
cases["duplicate_invoice_id"]={"invoices":[iv("I1"),iv("I1")],"payments":[]}
for n in (1,2,4,8,12,24):
 i,p,_=dense(n);cases[f"dense_{n}"]=payload(i,p)
cases["chain_24"]={"invoices":[iv(f"I{i}",day=f"2026-12-{i:02}") for i in range(1,25)],"payments":[pay(f"P{i}",day=f"2026-12-{i:02}") for i in range(1,25)]}
rng=random.Random(20261226)
customers=["Fictional Cafe","Fictional  Cafe","fictional cafe","Café","café","Straße","STRASSE","\u13a0","\uab70","A\u00a0B","A B","Other"]
amounts=["0.01","1","1.0","1.00","100.00","100.01","150.00","999999999999.99"]
dates=[f"2026-12-{i:02}" for i in range(1,6)]
for n in range(1500):
 ni=rng.randrange(25);np=rng.randrange(25)
 invs=[iv(f"I{i}",rng.choice(amounts), rng.choice(dates),rng.choice(customers)) for i in range(ni)]
 pays=[]
 for j in range(np):
  if pays and rng.random()<.09:
   row=deepcopy(rng.choice(pays))
   if rng.random()<.5:row["amount"]=rng.choice(amounts)
  elif invs and rng.random()<.72:
   q=rng.choice(invs);row=pay(f"P{j}",q["amount"],rng.choice(dates),q["invoice_id"] if rng.random()<.33 else "",q["customer"])
   if rng.random()<.1:row["amount"]=rng.choice(amounts)
   if rng.random()<.1:row["reference"]="missing"
   if rng.random()<.1:row["customer"]=rng.choice(customers)
  else:row=pay(f"P{j}",rng.choice(amounts),rng.choice(dates),"",rng.choice(customers))
  pays.append(row)
 add(f"random_{n:04}",invs,pays)
node_code='''require("./portfolio-demo/presets.js");const e=require("./portfolio-demo/engine.js"),fs=require("fs"),x=JSON.parse(fs.readFileSync(0,"utf8"));const out={};for(const [k,p] of Object.entries(x)){try{out[k]={result:e.runDemo(p,global.LEDGER_PRESETS)}}catch(err){out[k]={error:err.message}}}process.stdout.write(JSON.stringify(out));'''
start=time.perf_counter()
js=json.loads(subprocess.run(["node","-e",node_code],input=json.dumps(cases),text=True,capture_output=True,check=True,cwd=ROOT).stdout)
js_duration=time.perf_counter()-start
start=time.perf_counter();statuses=Counter();pairs=Counter();invalid=0;differences=[];valid=0;invoice_rows=payment_rows=0;row_failures=[]
for k,p in cases.items():
 try:py=run_demo(p)
 except ValueError as err:
  invalid+=1
  if "error" not in js[k]:differences.append((k,"expected error",str(err),js[k]))
  continue
 if "result" not in js[k]:differences.append((k,"unexpected JS error",js[k]));continue
 valid+=1;invoice_rows+=len(p["invoices"]);payment_rows+=len(p["payments"])
 actual=js[k]["result"]
 if actual!=py:
  # Check reasons separately from decisions and accounting.
  a=deepcopy(actual); b=deepcopy(py)
  for z in (a,b):
   for d in z["strategies"].values():
    for r in d["decisions"]:r.pop("reason",None)
  differences.append((k,"reason-only mismatch" if a==b else "semantic mismatch",actual,py))
 for strategy,d in py["strategies"].items():
  statuses.update((strategy,r["status"]) for r in d["decisions"])
  s=d["summary"];pairs[(strategy,s["matched_invoices"],s["review_rows"],s["duplicate_rows"])]+=1
  ids=[r["proposed"] for r in d["decisions"] if r["proposed"] is not None]
  if len(ids)!=len(set(ids)) or len(ids)!=s["matched_invoices"] or s["payment_rows"]!=s["matched_invoices"]+s["review_rows"]+s["duplicate_rows"]:row_failures.append((k,strategy))
elapsed=time.perf_counter()-start
out={"cases":len(cases),"valid":valid,"invalid":invalid,"invoice_rows":invoice_rows,"payment_rows":payment_rows,"distinct_count_triples":len(pairs),"status_counts":{"/".join(k):v for k,v in statuses.items()},"node_seconds_including_ipc":round(js_duration,3),"python_seconds":round(elapsed,3),"invariant_failures":row_failures,"parity_mismatches":len(differences),"mismatch_types":dict(Counter(d[1] for d in differences))}
Path("audit-results.json").write_text(json.dumps(out,indent=2))
Path("audit-mismatches.json").write_text(json.dumps(differences[:5],indent=2))
print(json.dumps(out,indent=2))
