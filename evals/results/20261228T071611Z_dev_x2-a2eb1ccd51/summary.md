# Eval 20261228T071611Z_dev_x2-a2eb1ccd51

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-a2eb1ccd51`, taxonomy v17, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.935 | 0.930 | 0.942 |
| recall | 0.924 | 0.916 | 0.935 |
| f1 | 0.929 | 0.923 | 0.934 |
| requirement_accuracy | 0.951 | 0.940 | 0.957 |
| seniority_accuracy | 0.950 | 0.946 | 0.959 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.958 | 0.986 |
| production_accuracy | 0.833 | 0.800 | 0.900 |
| production_signal_agreement | 0.915 | 0.857 | 1.000 |
| grounding_accuracy | 0.997 | 0.996 | 0.997 |
| group_f1 | 0.840 | 0.805 | 0.865 |
| rank_spearman | 0.962 | 0.949 | 0.974 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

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

Signal agreement where the class was right: 0.889 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | cloud |
| 6 | rag | machine-learning |
| 7 | cloud | evaluation |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | ci-cd | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 38
- software-engineering: 29
- agents: 11
- ai-ml: 10
- model-development: 8
- cybersecurity: 7
- machine-learning: 6
- llms: 6
- backend-development: 5
- frontend-development: 5
- data-engineering: 5
- networking: 5
- evaluation: 4
- mlops: 4
- nlp: 4

## Most-frequent extras (all runs)

- apis: 30
- ai-ml: 19
- testing: 16
- observability: 10
- software-engineering: 8
- machine-learning: 7
- data-pipelines: 7
- data-engineering: 7
- data-privacy-and-security: 6
- tool-calling: 6
- context-engineering: 6
- access-control: 5
- ai-deployment: 5
- cloud: 5
- workflow-automation: 4

## Proposed new skills (all runs)

- Looker: 8
- Dataflow: 6
- Pub/Sub: 6
- Triton: 5
- Hex: 5
- Design Patterns: 5
- SAFe: 4
- Scrum: 4
- JSON: 4
- Clustering: 4
- AWS ECS: 3
- Code Review: 3
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.917   0.970   0.943      0.957   1.000   1.000
Berlin             15   0.941   0.901   0.920      0.978   1.000   1.000
Frankfurt          13   0.939   0.906   0.922      0.897   1.000   1.000
New York           13   0.953   0.942   0.948      0.923   1.000   0.949
San Francisco      10   0.969   0.822   0.889      1.000   1.000   0.867
all of them        74   0.935   0.924   0.929      0.950   1.000   0.972
```
