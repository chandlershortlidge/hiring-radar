# Eval 20261228T151657Z_dev_x2-abd3b78d95

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-abd3b78d95`, taxonomy v19, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.930 | 0.927 | 0.933 |
| recall | 0.942 | 0.927 | 0.950 |
| f1 | 0.936 | 0.930 | 0.940 |
| requirement_accuracy | 0.952 | 0.950 | 0.957 |
| seniority_accuracy | 0.941 | 0.932 | 0.946 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.867 | 0.800 | 0.950 |
| production_signal_agreement | 0.843 | 0.750 | 1.000 |
| grounding_accuracy | 0.997 | 0.996 | 0.998 |
| group_f1 | 0.825 | 0.809 | 0.850 |
| rank_spearman | 0.958 | 0.953 | 0.963 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.889 | 1.000 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 1.000 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 1 | 0 |
| none | 1 | 0 | 10 |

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
| 6 | rag | software-engineering |
| 7 | cloud | cloud |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 21
- software-engineering: 11
- agents: 10
- model-development: 7
- cloud: 7
- mlops: 7
- evaluation: 6
- cybersecurity: 6
- data-privacy-and-security: 5
- backend-development: 5
- frontend-development: 5
- software-architecture: 5
- openai-api: 4
- testing: 4
- ai-ml: 4

## Most-frequent extras (all runs)

- ai-ml: 29
- apis: 28
- testing: 15
- software-engineering: 12
- observability: 9
- ai-deployment: 8
- data-engineering: 8
- ai-governance: 7
- data-privacy-and-security: 7
- tool-calling: 6
- context-engineering: 6
- cloud: 6
- access-control: 5
- data-pipelines: 4
- jupyter-notebooks: 3

## Proposed new skills (all runs)

- Looker: 9
- Hex: 6
- Dataflow: 6
- Pub/Sub: 6
- Triton: 5
- Agile Methods: 5
- Design Patterns: 5
- SAFe: 4
- Scrum: 4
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
not recorded       23   0.917   0.964   0.940      0.928   1.000   1.000
Berlin             15   0.920   0.937   0.928      1.000   1.000   1.000
Frankfurt          13   0.950   0.939   0.945      0.923   1.000   1.000
New York           13   0.927   0.951   0.938      0.923   1.000   0.923
San Francisco      10   0.980   0.868   0.921      0.933   1.000   0.900
all of them        74   0.930   0.942   0.936      0.941   1.000   0.972
```
