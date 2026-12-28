# Eval 20261228T052835Z_dev_x2-666c0268c6

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-666c0268c6`, taxonomy v16, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.939 | 0.936 | 0.942 |
| recall | 0.934 | 0.930 | 0.939 |
| f1 | 0.936 | 0.934 | 0.938 |
| requirement_accuracy | 0.950 | 0.948 | 0.952 |
| seniority_accuracy | 0.955 | 0.932 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.900 | 0.850 | 0.950 |
| production_signal_agreement | 0.875 | 0.750 | 1.000 |
| grounding_accuracy | 0.997 | 0.995 | 0.999 |
| group_f1 | 0.860 | 0.797 | 0.908 |
| rank_spearman | 0.967 | 0.965 | 0.968 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.800 | 1.000 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.900 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 1.000 over 8 Goldens.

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

- ai-deployment: 38
- software-engineering: 29
- ai-ml: 9
- agents: 8
- cybersecurity: 8
- model-development: 7
- backend-development: 7
- evaluation: 6
- machine-learning: 5
- data-privacy-and-security: 5
- frontend-development: 5
- mlops: 5
- cloud: 5
- observability: 4
- agent-state-management: 4

## Most-frequent extras (all runs)

- apis: 27
- ai-ml: 18
- testing: 13
- observability: 9
- software-engineering: 8
- data-pipelines: 7
- data-privacy-and-security: 7
- data-engineering: 7
- tool-calling: 6
- context-engineering: 6
- access-control: 5
- ai-deployment: 5
- machine-learning: 5
- cloud: 5
- ci-cd: 4

## Proposed new skills (all runs)

- Looker: 8
- Dataflow: 6
- Pub/Sub: 6
- Hex: 5
- Design Patterns: 5
- Triton: 4
- JSON: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Cluster Computing: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.917   0.968   0.942      0.957   1.000   1.000
Berlin             15   0.942   0.925   0.934      1.000   1.000   1.000
Frankfurt          13   0.946   0.920   0.932      0.923   1.000   1.000
New York           13   0.965   0.954   0.959      0.923   1.000   0.923
San Francisco      10   0.986   0.833   0.903      0.967   1.000   0.900
all of them        74   0.939   0.934   0.936      0.955   1.000   0.972
```
