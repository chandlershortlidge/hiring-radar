# Eval 20261228T123625Z_dev_x2-864ed61173

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-864ed61173`, taxonomy v18, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.929 | 0.925 | 0.931 |
| recall | 0.937 | 0.929 | 0.944 |
| f1 | 0.933 | 0.927 | 0.938 |
| requirement_accuracy | 0.952 | 0.951 | 0.953 |
| seniority_accuracy | 0.968 | 0.959 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.833 | 0.800 | 0.900 |
| production_signal_agreement | 0.868 | 0.857 | 0.889 |
| grounding_accuracy | 0.999 | 0.998 | 0.999 |
| group_f1 | 0.828 | 0.821 | 0.836 |
| rank_spearman | 0.960 | 0.957 | 0.963 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.778 | 0.875 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.818 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 0.857 over 7 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | cloud |
| 6 | rag | evaluation |
| 7 | cloud | software-engineering |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 38
- software-engineering: 28
- agents: 9
- machine-learning: 8
- model-development: 8
- ai-ml: 7
- backend-development: 6
- cloud: 5
- cybersecurity: 5
- frontend-development: 4
- evaluation: 4
- mlops: 4
- ai-infrastructure: 4
- software-architecture: 4
- data-engineering: 4

## Most-frequent extras (all runs)

- apis: 29
- ai-ml: 25
- testing: 14
- software-engineering: 11
- observability: 10
- data-pipelines: 9
- data-privacy-and-security: 8
- access-control: 7
- data-engineering: 7
- ai-governance: 6
- tool-calling: 6
- context-engineering: 6
- ai-deployment: 5
- software-architecture: 5
- cloud: 5

## Proposed new skills (all runs)

- Looker: 9
- Hex: 6
- Dataflow: 6
- Triton: 5
- Pub/Sub: 5
- Design Patterns: 5
- Information Retrieval: 4
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Search Ranking: 3
- Fivetran: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.914   0.967   0.940      0.957   1.000   1.000
Berlin             15   0.928   0.931   0.930      1.000   1.000   1.000
Frankfurt          13   0.948   0.933   0.941      0.923   1.000   1.000
New York           13   0.925   0.933   0.929      1.000   1.000   0.923
San Francisco      10   0.970   0.848   0.905      0.967   1.000   0.900
all of them        74   0.929   0.937   0.933      0.968   1.000   0.972
```
