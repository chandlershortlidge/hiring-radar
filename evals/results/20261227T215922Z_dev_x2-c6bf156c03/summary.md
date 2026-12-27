# Eval 20261227T215922Z_dev_x2-c6bf156c03

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-c6bf156c03`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.944 | 0.943 | 0.945 |
| recall | 0.923 | 0.920 | 0.927 |
| f1 | 0.933 | 0.932 | 0.935 |
| requirement_accuracy | 0.953 | 0.947 | 0.957 |
| seniority_accuracy | 0.955 | 0.946 | 0.973 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.883 | 0.850 | 0.900 |
| production_signal_agreement | 0.963 | 0.889 | 1.000 |
| grounding_accuracy | 0.996 | 0.992 | 1.000 |
| group_f1 | 0.875 | 0.836 | 0.912 |
| rank_spearman | 0.968 | 0.967 | 0.970 |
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

Signal agreement where the class was right: 1.000 over 9 Goldens.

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
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | ci-cd | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 45
- software-engineering: 34
- agents: 10
- ai-ml: 10
- model-development: 8
- cloud: 7
- networking: 6
- backend-development: 6
- frontend-development: 6
- cybersecurity: 6
- data-engineering: 6
- evaluation: 5
- machine-learning: 5
- observability: 5
- software-architecture: 5

## Most-frequent extras (all runs)

- apis: 29
- ai-ml: 16
- testing: 13
- observability: 9
- data-engineering: 8
- data-pipelines: 6
- data-privacy-and-security: 6
- ai-deployment: 6
- tool-calling: 6
- context-engineering: 6
- machine-learning: 5
- software-engineering: 5
- cloud: 4
- jupyter-notebooks: 3
- aws-s3: 3

## Proposed new skills (all runs)

- Looker: 6
- Dataflow: 6
- Pub/Sub: 6
- Triton: 5
- SAFe: 5
- Scrum: 5
- Agile Methods: 4
- JSON: 4
- Design Patterns: 4
- AWS Lambda: 3
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.934   0.959   0.947      0.971   1.000   1.000
Berlin             15   0.941   0.906   0.923      1.000   0.978   1.000
Frankfurt          13   0.953   0.916   0.934      0.897   1.000   1.000
New York           13   0.941   0.922   0.931      0.923   1.000   0.923
San Francisco      10   0.976   0.845   0.906      0.967   1.000   0.900
all of them        74   0.944   0.923   0.933      0.955   0.995   0.972
```
