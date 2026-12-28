# Eval 20261228T162018Z_dev_x2-4b035da884

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-4b035da884`, taxonomy v20, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.930 | 0.928 | 0.931 |
| recall | 0.935 | 0.927 | 0.940 |
| f1 | 0.932 | 0.928 | 0.936 |
| requirement_accuracy | 0.940 | 0.937 | 0.941 |
| seniority_accuracy | 0.941 | 0.932 | 0.946 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.977 | 0.972 | 0.986 |
| production_accuracy | 0.883 | 0.850 | 0.900 |
| production_signal_agreement | 0.810 | 0.667 | 0.889 |
| grounding_accuracy | 0.994 | 0.993 | 0.995 |
| group_f1 | 0.831 | 0.819 | 0.846 |
| rank_spearman | 0.960 | 0.954 | 0.969 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.875 | 0.875 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 0.909 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 1 | 0 |
| none | 1 | 0 | 10 |

Signal agreement where the class was right: 0.875 over 8 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | cloud |
| 7 | cloud | machine-learning |
| 8 | machine-learning | software-engineering |
| 9 | aws | ci-cd |
| 10 | ci-cd | aws |

## Most-missed skills (all runs)

- software-engineering: 21
- ai-deployment: 21
- agents: 10
- mlops: 8
- cloud: 7
- machine-learning: 6
- model-development: 6
- backend-development: 6
- evaluation: 6
- software-architecture: 6
- cybersecurity: 6
- ai-ml: 5
- data-privacy-and-security: 5
- frontend-development: 5
- testing: 4

## Most-frequent extras (all runs)

- ai-ml: 29
- apis: 27
- testing: 13
- observability: 9
- ai-deployment: 8
- software-engineering: 7
- data-engineering: 7
- machine-learning: 6
- access-control: 6
- ai-governance: 6
- data-pipelines: 6
- tool-calling: 6
- context-engineering: 6
- data-privacy-and-security: 5
- software-architecture: 4

## Proposed new skills (all runs)

- Looker: 9
- Triton: 6
- Hex: 6
- Design Patterns: 5
- Dataflow: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Information Retrieval: 3
- Search Ranking: 3
- Fivetran: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.920   0.970   0.944      0.913   1.000   1.000
Berlin             15   0.923   0.923   0.923      0.978   1.000   1.000
Frankfurt          13   0.940   0.925   0.933      0.923   1.000   1.000
New York           13   0.928   0.893   0.910      0.974   1.000   0.949
San Francisco      10   0.968   0.895   0.930      0.933   1.000   0.900
all of them        74   0.930   0.935   0.932      0.941   1.000   0.977
```
