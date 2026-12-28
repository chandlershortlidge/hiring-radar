# Eval 20261228T170659Z_dev_x2-4b035da884

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-4b035da884`, taxonomy v20, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.933 | 0.928 | 0.936 |
| recall | 0.943 | 0.935 | 0.950 |
| f1 | 0.938 | 0.936 | 0.943 |
| requirement_accuracy | 0.939 | 0.939 | 0.941 |
| seniority_accuracy | 0.964 | 0.946 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.977 | 0.972 | 0.986 |
| production_accuracy | 0.850 | 0.850 | 0.850 |
| production_signal_agreement | 0.847 | 0.778 | 0.889 |
| grounding_accuracy | 0.996 | 0.994 | 0.997 |
| group_f1 | 0.840 | 0.807 | 0.874 |
| rank_spearman | 0.962 | 0.958 | 0.965 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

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

Signal agreement where the class was right: 0.778 over 9 Goldens.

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
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 23
- software-engineering: 22
- agents: 12
- mlops: 7
- cybersecurity: 7
- model-development: 6
- backend-development: 6
- cloud: 6
- frontend-development: 5
- evaluation: 5
- software-architecture: 5
- prompt-engineering: 4
- data-privacy-and-security: 4
- ai-ml: 4
- testing: 3

## Most-frequent extras (all runs)

- ai-ml: 31
- apis: 29
- testing: 12
- observability: 9
- ai-deployment: 8
- data-engineering: 7
- ai-governance: 6
- data-pipelines: 6
- data-privacy-and-security: 6
- tool-calling: 6
- context-engineering: 6
- machine-learning: 6
- workflow-automation: 4
- access-control: 4
- cloud: 4

## Proposed new skills (all runs)

- Looker: 8
- Triton: 6
- Design Patterns: 6
- Hex: 5
- JSON: 4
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

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.929   0.974   0.951      0.957   1.000   1.000
Berlin             15   0.914   0.918   0.916      0.978   1.000   1.000
Frankfurt          13   0.948   0.927   0.938      0.923   1.000   1.000
New York           13   0.937   0.954   0.945      0.974   1.000   0.949
San Francisco      10   0.969   0.901   0.933      1.000   1.000   0.900
all of them        74   0.933   0.943   0.938      0.964   1.000   0.977
```
