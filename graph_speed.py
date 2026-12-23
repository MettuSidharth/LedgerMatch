"""Compare the old repeated-matching oracle with the optimized graph method."""
import json
from statistics import median
from time import perf_counter
from graph_oracle import forced_matching as reference
from ledgermatch import forced_matching as optimized

def run():
    result=[]
    for size in (50,100,200):
        edges={i:[str(j) for j in range(i+1)] for i in range(size)}
        record={"vertices_per_side":size,"edges":sum(map(len,edges.values()))}
        expected=None
        for name, fn in (("reference",reference),("optimized",optimized)):
            times=[]
            for _ in range(3):
                start=perf_counter()
                outcome=fn(edges)
                times.append((perf_counter()-start)*1000)
                if expected is None:
                    expected=outcome
                assert expected==outcome
            record[name+"_median_ms"]=round(median(times),3)
        record["speedup"]=round(record["reference_median_ms"]/record["optimized_median_ms"],2)
        result.append(record)
    return result

if __name__=="__main__":
    print(json.dumps(run(),indent=2))
