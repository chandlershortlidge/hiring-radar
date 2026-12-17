# Eval 20261217T063716Z_dev_x2-8975b33d10

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-8975b33d10`, taxonomy v14, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.938 | 0.933 | 0.947 |
| recall | 0.924 | 0.915 | 0.930 |
| f1 | 0.931 | 0.924 | 0.937 |
| requirement_accuracy | 0.948 | 0.945 | 0.952 |
| seniority_accuracy | 0.932 | 0.919 | 0.946 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.972 | 0.958 | 0.986 |
| production_accuracy | 0.817 | 0.750 | 0.900 |
| production_signal_agreement | 0.958 | 0.875 | 1.000 |
| grounding_accuracy | 0.997 | 0.997 | 0.998 |
| group_f1 | 0.854 | 0.810 | 0.895 |
| rank_spearman | 0.962 | 0.958 | 0.965 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.750 | 0.750 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.750 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 6 | 0 | 2 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 1.000 over 6 Goldens.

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
| 7 | cloud | aws |
| 8 | machine-learning | machine-learning |
| 9 | aws | software-engineering |
| 10 | apis | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 30
- agents: 11
- apis: 11
- ai-ml: 10
- machine-learning: 9
- model-development: 7
- backend-development: 6
- cybersecurity: 6
- data-engineering: 6
- data-privacy-and-security: 5
- frontend-development: 5
- cloud: 5
- ml-engineering: 4
- hallucination-detection: 4

## Most-frequent extras (all runs)

- ai-ml: 20
- testing: 15
- observability: 14
- software-engineering: 11
- data-privacy-and-security: 8
- data-engineering: 8
- data-pipelines: 7
- ai-deployment: 7
- tool-calling: 6
- context-engineering: 6
- access-control: 6
- git: 5
- workflow-automation: 5
- cloud: 5
- machine-learning: 4

## Proposed new skills (all runs)

- Looker: 9
- Hex: 6
- JSON: 5
- Dataflow: 5
- Pub/Sub: 5
- Design Patterns: 5
- Triton: 4
- Voicebots: 4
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
not recorded       23   0.929   0.968   0.948      0.855   1.000   1.000
Berlin             15   0.934   0.894   0.914      0.978   0.978   1.000
Frankfurt          13   0.931   0.911   0.921      1.000   1.000   1.000
New York           13   0.953   0.934   0.944      0.923   1.000   0.923
San Francisco      10   0.977   0.843   0.905      0.967   1.000   0.900
all of them        74   0.938   0.924   0.931      0.932   0.995   0.972
```
