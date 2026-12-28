# Eval 20261228T202639Z_dev_x2-0d4486dc81

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-0d4486dc81`, taxonomy v20, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.925 | 0.921 | 0.928 |
| recall | 0.943 | 0.939 | 0.947 |
| f1 | 0.934 | 0.930 | 0.937 |
| requirement_accuracy | 0.942 | 0.941 | 0.942 |
| seniority_accuracy | 0.927 | 0.910 | 0.949 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.973 | 0.973 | 0.973 |
| production_accuracy | 0.833 | 0.792 | 0.875 |
| production_signal_agreement | 0.819 | 0.778 | 0.900 |
| grounding_accuracy | 0.995 | 0.992 | 0.998 |
| group_f1 | 0.845 | 0.828 | 0.854 |
| rank_spearman | 0.962 | 0.957 | 0.967 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.833 | 1.000 |
| nice_to_have | 1 | — | 0.000 |
| none | 13 | 0.917 | 0.846 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 10 | 0 | 0 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 11 |

Signal agreement where the class was right: 0.900 over 10 Goldens.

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
| 8 | machine-learning | software-engineering |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 27
- ai-deployment: 22
- agents: 13
- backend-development: 6
- mlops: 6
- data-privacy-and-security: 5
- llms: 5
- frontend-development: 5
- evaluation: 5
- observability: 5
- cloud: 5
- cybersecurity: 5
- testing: 4
- ml-engineering: 4
- apis: 4

## Most-frequent extras (all runs)

- ai-ml: 39
- apis: 29
- testing: 15
- observability: 9
- ai-deployment: 9
- machine-learning: 8
- software-engineering: 7
- ai-governance: 7
- tool-calling: 7
- data-privacy-and-security: 6
- data-engineering: 6
- context-engineering: 6
- cloud: 6
- ai-developer-tooling: 6
- access-control: 5

## Proposed new skills (all runs)

- Looker: 8
- Triton: 6
- Claude: 6
- Design Patterns: 5
- Hex: 5
- Clustering: 4
- Dataflow: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- lm-evaluation-harness: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.914   0.969   0.941      0.926   1.000   1.000
Berlin             15   0.918   0.923   0.921      0.978   1.000   1.000
Frankfurt          13   0.937   0.929   0.933      0.769   1.000   1.000
New York           13   0.922   0.959   0.940      1.000   1.000   0.923
San Francisco      10   0.978   0.892   0.933      0.967   1.000   0.900
all of them        78   0.925   0.943   0.934      0.927   1.000   0.973
```
