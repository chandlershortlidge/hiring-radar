# Eval 20261228T172525Z_dev_x2-abd3b78d95

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-abd3b78d95`, taxonomy v19, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.928 | 0.924 | 0.930 |
| recall | 0.944 | 0.941 | 0.947 |
| f1 | 0.936 | 0.932 | 0.938 |
| requirement_accuracy | 0.941 | 0.937 | 0.943 |
| seniority_accuracy | 0.944 | 0.923 | 0.962 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 1.000 | 1.000 | 1.000 |
| production_accuracy | 0.833 | 0.833 | 0.833 |
| production_signal_agreement | 0.896 | 0.800 | 1.000 |
| grounding_accuracy | 0.996 | 0.992 | 0.998 |
| group_f1 | 0.857 | 0.849 | 0.866 |
| rank_spearman | 0.962 | 0.960 | 0.966 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.750 | 0.900 |
| nice_to_have | 1 | — | 0.000 |
| none | 13 | 0.917 | 0.846 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 9 | 0 | 1 |
| nice_to_have | 1 | 0 | 0 |
| none | 2 | 0 | 11 |

Signal agreement where the class was right: 0.889 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | software-engineering |
| 7 | cloud | cloud |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 20
- software-engineering: 18
- agents: 11
- cybersecurity: 7
- cloud: 6
- model-development: 6
- data-privacy-and-security: 6
- backend-development: 6
- mlops: 6
- testing: 5
- frontend-development: 5
- llms: 5
- evaluation: 5
- observability: 4
- ml-engineering: 4

## Most-frequent extras (all runs)

- ai-ml: 33
- apis: 26
- software-engineering: 16
- testing: 15
- observability: 10
- data-engineering: 9
- ai-deployment: 8
- access-control: 6
- data-pipelines: 6
- tool-calling: 6
- context-engineering: 6
- ai-developer-tooling: 6
- ai-governance: 4
- data-privacy-and-security: 4
- ci-cd: 4

## Proposed new skills (all runs)

- Looker: 9
- Triton: 6
- Hex: 6
- Dataflow: 6
- Design Patterns: 6
- Pub/Sub: 6
- JSON: 5
- Clustering: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.911   0.967   0.938      0.951   1.000   1.000
Berlin             15   0.922   0.921   0.921      0.978   1.000   1.000
Frankfurt          13   0.939   0.933   0.936      0.897   1.000   1.000
New York           13   0.940   0.954   0.947      0.949   1.000   1.000
San Francisco      10   0.981   0.915   0.947      0.933   1.000   1.000
all of them        78   0.928   0.944   0.936      0.944   1.000   1.000
```
