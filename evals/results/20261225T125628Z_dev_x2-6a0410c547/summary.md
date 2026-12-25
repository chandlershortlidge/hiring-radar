# Eval 20261225T125628Z_dev_x2-6a0410c547

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-6a0410c547`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.936 | 0.933 | 0.939 |
| recall | 0.918 | 0.905 | 0.929 |
| f1 | 0.927 | 0.922 | 0.931 |
| requirement_accuracy | 0.947 | 0.944 | 0.948 |
| seniority_accuracy | 0.941 | 0.919 | 0.959 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.991 | 0.972 | 1.000 |
| production_accuracy | 0.833 | 0.800 | 0.900 |
| production_signal_agreement | 0.944 | 0.833 | 1.000 |
| grounding_accuracy | 0.998 | 0.996 | 1.000 |
| group_f1 | 0.829 | 0.816 | 0.838 |
| rank_spearman | 0.960 | 0.956 | 0.965 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.857 | 0.750 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.769 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 6 | 0 | 2 |
| nice_to_have | 0 | 0 | 1 |
| none | 1 | 0 | 10 |

Signal agreement where the class was right: 0.833 over 6 Goldens.

Errors in run 1: 2

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | evaluation |
| 5 | evaluation | cloud |
| 6 | rag | rag |
| 7 | cloud | ci-cd |
| 8 | machine-learning | aws |
| 9 | aws | software-engineering |
| 10 | apis | machine-learning |

## Most-missed skills (all runs)

- ai-deployment: 44
- software-engineering: 35
- ai-ml: 12
- machine-learning: 12
- apis: 11
- agents: 10
- frontend-development: 8
- model-development: 7
- cybersecurity: 7
- data-privacy-and-security: 5
- cloud: 5
- backend-development: 5
- data-engineering: 5
- explainable-ai: 4
- software-architecture: 4

## Most-frequent extras (all runs)

- testing: 17
- ai-ml: 17
- observability: 14
- software-engineering: 12
- data-privacy-and-security: 9
- data-pipelines: 8
- data-engineering: 7
- access-control: 6
- ai-deployment: 6
- software-architecture: 6
- tool-calling: 6
- context-engineering: 6
- ci-cd: 5
- workflow-automation: 5
- machine-learning: 4

## Proposed new skills (all runs)

- Looker: 9
- Triton: 6
- Hex: 6
- Dataflow: 6
- Design Patterns: 6
- Pub/Sub: 6
- JSON: 5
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
not recorded       23   0.916   0.956   0.935      0.913   1.000   1.000
Berlin             15   0.937   0.910   0.923      1.000   1.000   1.000
Frankfurt          13   0.941   0.879   0.909      0.897   0.974   0.974
New York           13   0.968   0.949   0.958      0.923   1.000   1.000
San Francisco      10   0.983   0.823   0.896      1.000   1.000   0.967
all of them        74   0.936   0.918   0.927      0.941   0.995   0.991
```
