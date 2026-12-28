# Eval 20261228T062833Z_dev_x2-a2eb1ccd51

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-a2eb1ccd51`, taxonomy v17, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.935 | 0.930 | 0.937 |
| recall | 0.931 | 0.925 | 0.939 |
| f1 | 0.933 | 0.930 | 0.938 |
| requirement_accuracy | 0.953 | 0.950 | 0.959 |
| seniority_accuracy | 0.928 | 0.878 | 0.959 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.917 | 0.900 | 0.950 |
| production_signal_agreement | 0.963 | 0.889 | 1.000 |
| grounding_accuracy | 0.998 | 0.996 | 0.999 |
| group_f1 | 0.821 | 0.803 | 0.854 |
| rank_spearman | 0.963 | 0.958 | 0.973 |
| top10_overlap | 0.967 | 0.900 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.889 | 1.000 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.909 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 0 | 1 |
| none | 1 | 0 | 10 |

Signal agreement where the class was right: 1.000 over 8 Goldens.

Errors in run 1: 2

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | cloud |
| 7 | cloud | ci-cd |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | ci-cd | observability |

## Most-missed skills (all runs)

- ai-deployment: 43
- software-engineering: 31
- agents: 10
- ai-ml: 10
- backend-development: 7
- model-development: 7
- cybersecurity: 7
- data-privacy-and-security: 6
- cloud: 6
- data-engineering: 5
- machine-learning: 4
- networking: 4
- observability: 4
- software-architecture: 4
- hallucination-detection: 4

## Most-frequent extras (all runs)

- apis: 29
- ai-ml: 17
- testing: 15
- observability: 10
- software-engineering: 9
- data-privacy-and-security: 8
- access-control: 7
- data-pipelines: 7
- ai-deployment: 7
- tool-calling: 6
- data-engineering: 6
- cloud: 6
- context-engineering: 6
- ci-cd: 5
- workflow-automation: 5

## Proposed new skills (all runs)

- Looker: 9
- Triton: 6
- Hex: 6
- Dataflow: 6
- Pub/Sub: 6
- Design Patterns: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3
- Hightouch: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.917   0.965   0.940      0.913   1.000   1.000
Berlin             15   0.931   0.921   0.926      0.956   1.000   1.000
Frankfurt          13   0.948   0.924   0.935      0.897   1.000   1.000
New York           13   0.956   0.948   0.952      0.923   1.000   0.923
San Francisco      10   0.976   0.830   0.897      0.967   1.000   0.900
all of them        74   0.935   0.931   0.933      0.928   1.000   0.972
```
