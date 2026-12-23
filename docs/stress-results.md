# Stress testing and source provenance

## Synthetic adversity
`stress_benchmark.py` generates independently seeded development (20261223) and held-out (20261224) variations of the same 20 scenario types. These are authored synthetic cases, not statistically independent business records. The holdout includes false references that nevertheless match visible fields, missing invoices, partial payments with exact-amount collisions, competing payments, duplicate IDs, name noise, date constraints and symmetric ambiguity.

| Strategy | Correct links | Wrong links | Held true links | Held no-full-link |
|---|---:|---:|---:|---:|
| Strict | 50 | 30 | 161 | 80 |
| Graph | 108 | 30 | 103 | 80 |
| References only (comparison) | 30 | 10 | 181 | 100 |

The 30 wrong graph links arise from ten plausible wrong references, ten missing-invoice collisions and ten partial payment collisions. These are indistinguishable under the available fields: even a different maximum matching algorithm cannot recover hidden evidence. Human validation or independent bank transaction identifiers are necessary; never automatically settle payment records. Do not claim perfect accuracy.

The dense stress case of 10,000 payments and 10,000 invoices implies 100 million theoretical edges. The preflight held all without materializing the graph. Timings and size sweeps are recorded in examples/stress-benchmark.json; graph-speed.json compares the reference forced-edge implementation against the optimized one, not real financial latency.

## Public labelled data

Source: [MoteML match-payment-bench](https://huggingface.co/datasets/moteml/match-payment-bench), revision cb5dd5b28bef0dd93d2651b36f9651042798582c, Urbana subset. The source note identifies [City of Urbana Open Expenditures](https://illinois-edp.data.socrata.com/d/p34w-i7rn) as public domain; dataset publisher lists public-domain-and-CC-BY licensing. The five downloaded files have pinned SHA256 values in public_benchmark.py. Raw names/IDs are anonymized in memory; the answer key is used only by the scoring layer and never supplied as a payment reference. No raw public records are redistributed, only aggregate results. This is a single-currency USD batch evaluation, not the publisher's sequential multi-invoice task or a representative set of all banks. The bank-text variant's negative amounts denote outflows; the adapter uses their positive magnitude.

- 555 invoice rows, 11 excluded outside positive-cent and date contract.
- 370 register payments: 286 single full invoice labels, 84 multi/no-full-link labels. Both strategies proposed 279 links; 278 correct, 1 wrong; 8 full links held and 83 multi/no-full links held. Scoped precision 278/279, recall 278/286 (not general accuracy).
- 370 noisy bank descriptions: 0 proposed links, all held; 286 full-link labels not recovered. Exact names cannot match altered payee descriptions. This weakness needs independent reliable identifiers or a separately validated entity-resolution system; guessing would raise false-link risk.

See examples/public-register-benchmark.json for exact aggregate results and source checksums.
