# Eval 20261225T134217Z_dev_x2-6a0410c547

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-6a0410c547`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.936 | 0.935 | 0.937 |
| recall | 0.929 | 0.927 | 0.931 |
| f1 | 0.932 | 0.932 | 0.933 |
| requirement_accuracy | 0.949 | 0.946 | 0.952 |
| seniority_accuracy | 0.941 | 0.932 | 0.946 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 1.000 | 1.000 | 1.000 |
| production_accuracy | 0.883 | 0.850 | 0.900 |
| production_signal_agreement | 0.926 | 0.778 | 1.000 |
| grounding_accuracy | 0.997 | 0.997 | 0.997 |
| group_f1 | 0.863 | 0.834 | 0.897 |
| rank_spearman | 0.965 | 0.960 | 0.970 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.800 | 1.000 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 1.000 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 1 | 0 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 1.000 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | cloud |
| 5 | evaluation | evaluation |
| 6 | rag | rag |
| 7 | cloud | ci-cd |
| 8 | machine-learning | machine-learning |
| 9 | aws | software-engineering |
| 10 | apis | aws |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 31
- apis: 13
- ai-ml: 9
- agents: 8
- model-development: 7
- cloud: 7
- backend-development: 6
- cybersecurity: 6
- frontend-development: 5
- observability: 5
- llms: 5
- machine-learning: 4
- data-privacy-and-security: 4
- ai-infrastructure: 4

## Most-frequent extras (all runs)

- ai-ml: 21
- testing: 14
- observability: 14
- software-engineering: 8
- data-pipelines: 8
- data-engineering: 8
- ai-deployment: 7
- cloud: 7
- access-control: 6
- data-privacy-and-security: 6
- tool-calling: 6
- ci-cd: 6
- context-engineering: 6
- software-architecture: 5
- workflow-automation: 5

## Proposed new skills (all runs)

- Looker: 7
- Dataflow: 6
- Pub/Sub: 6
- Triton: 5
- Design Patterns: 5
- Hex: 4
- Clustering: 4
- JSON: 4
- AWS Lambda: 3
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.923   0.963   0.942      0.870   1.000   1.000
Berlin             15   0.939   0.920   0.929      1.000   0.978   1.000
Frankfurt          13   0.932   0.919   0.925      0.974   1.000   1.000
New York           13   0.957   0.940   0.948      0.923   1.000   1.000
San Francisco      10   0.973   0.832   0.897      1.000   1.000   1.000
all of them        74   0.936   0.929   0.932      0.941   0.995   1.000
```
