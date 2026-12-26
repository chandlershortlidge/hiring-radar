# Eval 20261226T133247Z_dev_x2-bc9e8e96f2

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-bc9e8e96f2`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.946 | 0.943 | 0.950 |
| recall | 0.922 | 0.918 | 0.925 |
| f1 | 0.933 | 0.931 | 0.936 |
| requirement_accuracy | 0.949 | 0.947 | 0.953 |
| seniority_accuracy | 0.946 | 0.919 | 0.959 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.967 | 0.958 | 0.972 |
| production_accuracy | 0.850 | 0.800 | 0.900 |
| production_signal_agreement | 0.963 | 0.889 | 1.000 |
| grounding_accuracy | 0.997 | 0.996 | 0.998 |
| group_f1 | 0.878 | 0.844 | 0.901 |
| rank_spearman | 0.966 | 0.962 | 0.971 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.727 | 1.000 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 1.000 | 0.727 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 1 | 0 |
| none | 3 | 0 | 8 |

Signal agreement where the class was right: 0.889 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | cloud |
| 5 | evaluation | rag |
| 6 | rag | evaluation |
| 7 | cloud | machine-learning |
| 8 | machine-learning | ci-cd |
| 9 | aws | aws |
| 10 | apis | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 35
- agents: 12
- apis: 12
- model-development: 10
- ai-ml: 9
- llms: 7
- machine-learning: 7
- backend-development: 6
- frontend-development: 6
- software-architecture: 6
- cloud: 6
- cybersecurity: 6
- networking: 5
- evaluation: 5

## Most-frequent extras (all runs)

- ai-ml: 16
- testing: 14
- observability: 12
- data-engineering: 9
- software-engineering: 8
- data-privacy-and-security: 8
- tool-calling: 6
- context-engineering: 6
- access-control: 5
- ai-deployment: 5
- cloud: 5
- data-pipelines: 5
- machine-learning: 4
- jupyter-notebooks: 3
- chain-of-thought: 3

## Proposed new skills (all runs)

- Looker: 8
- Dataflow: 6
- Design Patterns: 6
- Pub/Sub: 6
- Triton: 5
- Hex: 5
- Clustering: 4
- JSON: 4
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
not recorded       23   0.933   0.960   0.947      0.899   1.000   1.000
Berlin             15   0.947   0.909   0.928      1.000   0.978   1.000
Frankfurt          13   0.937   0.913   0.925      0.949   1.000   1.000
New York           13   0.970   0.926   0.948      0.923   1.000   0.923
San Francisco      10   0.983   0.820   0.894      1.000   1.000   0.867
all of them        74   0.946   0.922   0.933      0.946   0.995   0.967
```
