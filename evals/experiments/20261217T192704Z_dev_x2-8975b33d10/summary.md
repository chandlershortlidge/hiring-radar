# Eval 20261217T192704Z_dev_x2-8975b33d10

- split: `dev`, goldens: 74, repeats: 5
- model: `claude-haiku-5-5`, extractor: `x2-8975b33d10`, taxonomy v14, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.935 | 0.932 | 0.935 |
| recall | 0.929 | 0.925 | 0.933 |
| f1 | 0.932 | 0.929 | 0.934 |
| requirement_accuracy | 0.950 | 0.946 | 0.953 |
| seniority_accuracy | 0.962 | 0.946 | 0.973 |
| german_accuracy | 0.992 | 0.972 | 1.000 |
| degree_accuracy | 0.977 | 0.972 | 0.986 |
| production_accuracy | 0.910 | 0.800 | 0.950 |
| production_signal_agreement | 0.911 | 0.778 | 1.000 |
| grounding_accuracy | 0.997 | 0.992 | 0.999 |
| group_f1 | 0.858 | 0.805 | 0.895 |
| rank_spearman | 0.967 | 0.963 | 0.971 |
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
| 7 | cloud | machine-learning |
| 8 | machine-learning | software-engineering |
| 9 | aws | aws |
| 10 | apis | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 66
- software-engineering: 48
- apis: 22
- agents: 19
- ai-ml: 17
- model-development: 12
- backend-development: 10
- data-engineering: 10
- machine-learning: 9
- frontend-development: 9
- cybersecurity: 9
- cloud: 8
- software-architecture: 7
- prompt-engineering: 6
- networking: 6

## Most-frequent extras (all runs)

- ai-ml: 32
- testing: 26
- observability: 21
- software-engineering: 19
- data-engineering: 15
- access-control: 13
- data-pipelines: 11
- data-privacy-and-security: 11
- ai-deployment: 11
- machine-learning: 11
- tool-calling: 10
- software-architecture: 10
- context-engineering: 10
- mlops: 9
- cloud: 8

## Proposed new skills (all runs)

- Looker: 14
- Dataflow: 10
- Pub/Sub: 10
- Triton: 9
- Hex: 9
- Clustering: 8
- Design Patterns: 8
- Workflow Orchestration: 6
- Agile Methods: 6
- SAFe: 6
- Scrum: 6
- Data Mining: 5
- ASIC: 5
- CUDA Graphs: 5
- CuTe DSL: 5

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.924   0.965   0.944      0.965   1.000   1.000
Berlin             15   0.930   0.916   0.923      0.987   0.960   0.987
Frankfurt          13   0.940   0.915   0.928      0.954   1.000   1.000
New York           13   0.940   0.944   0.942      0.923   1.000   0.938
San Francisco      10   0.976   0.840   0.903      0.980   1.000   0.940
all of them        74   0.935   0.929   0.932      0.962   0.992   0.977
```
