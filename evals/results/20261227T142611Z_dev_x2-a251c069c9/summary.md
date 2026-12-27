# Eval 20261227T142611Z_dev_x2-a251c069c9

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-a251c069c9`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.941 | 0.938 | 0.943 |
| recall | 0.926 | 0.921 | 0.928 |
| f1 | 0.933 | 0.931 | 0.936 |
| requirement_accuracy | 0.951 | 0.947 | 0.956 |
| seniority_accuracy | 0.955 | 0.932 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.967 | 0.958 | 0.972 |
| production_accuracy | 0.917 | 0.900 | 0.950 |
| production_signal_agreement | 0.917 | 0.750 | 1.000 |
| grounding_accuracy | 0.996 | 0.992 | 0.999 |
| group_f1 | 0.837 | 0.768 | 0.910 |
| rank_spearman | 0.962 | 0.955 | 0.970 |
| top10_overlap | 0.867 | 0.800 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.889 | 1.000 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.909 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 0 | 1 |
| none | 1 | 0 | 10 |

Signal agreement where the class was right: 0.750 over 8 Goldens.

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
| 7 | cloud | machine-learning |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | apis | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 38
- software-engineering: 32
- apis: 13
- agents: 11
- ai-ml: 9
- cybersecurity: 8
- model-development: 7
- data-privacy-and-security: 6
- backend-development: 6
- data-engineering: 6
- frontend-development: 5
- mlops: 5
- machine-learning: 4
- networking: 4
- ray: 4

## Most-frequent extras (all runs)

- ai-ml: 18
- observability: 15
- testing: 12
- data-pipelines: 9
- data-privacy-and-security: 8
- data-engineering: 8
- ai-deployment: 6
- tool-calling: 6
- cloud: 6
- workflow-automation: 6
- context-engineering: 6
- software-architecture: 5
- machine-learning: 5
- chain-of-thought: 4
- mlops: 4

## Proposed new skills (all runs)

- Looker: 9
- Hex: 6
- Dataflow: 5
- Pub/Sub: 5
- Triton: 4
- JSON: 4
- Design Patterns: 4
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3
- Hightouch: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.921   0.950   0.935      0.957   1.000   1.000
Berlin             15   0.943   0.925   0.934      0.978   1.000   1.000
Frankfurt          13   0.943   0.915   0.928      0.949   1.000   1.000
New York           13   0.971   0.940   0.955      0.923   1.000   0.923
San Francisco      10   0.983   0.841   0.906      0.967   1.000   0.867
all of them        74   0.941   0.926   0.933      0.955   1.000   0.967
```
