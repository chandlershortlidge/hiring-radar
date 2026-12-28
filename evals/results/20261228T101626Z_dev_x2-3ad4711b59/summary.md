# Eval 20261228T101626Z_dev_x2-3ad4711b59

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-3ad4711b59`, taxonomy v17, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.932 | 0.929 | 0.935 |
| recall | 0.935 | 0.930 | 0.938 |
| f1 | 0.933 | 0.929 | 0.936 |
| requirement_accuracy | 0.954 | 0.950 | 0.957 |
| seniority_accuracy | 0.959 | 0.946 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.867 | 0.800 | 0.950 |
| production_signal_agreement | 0.963 | 0.889 | 1.000 |
| grounding_accuracy | 0.997 | 0.993 | 1.000 |
| group_f1 | 0.845 | 0.797 | 0.872 |
| rank_spearman | 0.966 | 0.961 | 0.969 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.727 | 1.000 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.889 | 0.727 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 0 | 1 |
| none | 3 | 0 | 8 |

Signal agreement where the class was right: 1.000 over 8 Goldens.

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

- ai-deployment: 40
- software-engineering: 24
- agents: 12
- ai-ml: 9
- model-development: 8
- cybersecurity: 7
- backend-development: 6
- cloud: 5
- data-engineering: 5
- evaluation: 4
- data-privacy-and-security: 4
- frontend-development: 4
- mlops: 4
- ai-infrastructure: 4
- software-architecture: 4

## Most-frequent extras (all runs)

- apis: 27
- ai-ml: 23
- testing: 14
- observability: 10
- software-engineering: 9
- data-engineering: 8
- data-privacy-and-security: 7
- ai-deployment: 7
- access-control: 6
- data-pipelines: 6
- tool-calling: 6
- context-engineering: 6
- mlops: 6
- software-architecture: 5
- ci-cd: 5

## Proposed new skills (all runs)

- Looker: 8
- Triton: 6
- Dataflow: 6
- Design Patterns: 6
- Pub/Sub: 6
- Hex: 5
- Agile Methods: 4
- JSON: 4
- GitLab: 4
- Amazon ECS: 3
- AWS Lambda: 3
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.918   0.969   0.943      0.942   1.000   1.000
Berlin             15   0.925   0.922   0.923      1.000   1.000   1.000
Frankfurt          13   0.946   0.922   0.933      0.923   1.000   1.000
New York           13   0.937   0.948   0.942      0.949   1.000   0.923
San Francisco      10   0.980   0.845   0.907      1.000   1.000   0.900
all of them        74   0.932   0.935   0.933      0.959   1.000   0.972
```
