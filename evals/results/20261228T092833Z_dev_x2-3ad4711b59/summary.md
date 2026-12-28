# Eval 20261228T092833Z_dev_x2-3ad4711b59

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-3ad4711b59`, taxonomy v17, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.938 | 0.930 | 0.943 |
| recall | 0.929 | 0.927 | 0.931 |
| f1 | 0.934 | 0.930 | 0.937 |
| requirement_accuracy | 0.956 | 0.953 | 0.959 |
| seniority_accuracy | 0.937 | 0.919 | 0.959 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.972 | 0.958 | 0.986 |
| production_accuracy | 0.817 | 0.700 | 0.900 |
| production_signal_agreement | 0.787 | 0.750 | 0.833 |
| grounding_accuracy | 0.998 | 0.997 | 0.999 |
| group_f1 | 0.829 | 0.803 | 0.883 |
| rank_spearman | 0.965 | 0.959 | 0.971 |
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
| 6 | rag | cloud |
| 7 | cloud | machine-learning |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | ci-cd | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 40
- software-engineering: 33
- model-development: 10
- cloud: 7
- ai-ml: 7
- agents: 6
- backend-development: 6
- software-architecture: 6
- cybersecurity: 6
- data-privacy-and-security: 5
- observability: 5
- data-engineering: 5
- evaluation: 4
- frontend-development: 4
- mlops: 4

## Most-frequent extras (all runs)

- apis: 28
- testing: 14
- ai-ml: 14
- data-privacy-and-security: 10
- observability: 10
- ai-deployment: 8
- data-pipelines: 7
- data-engineering: 7
- tool-calling: 6
- context-engineering: 6
- machine-learning: 5
- software-engineering: 5
- cloud: 5
- access-control: 4
- chain-of-thought: 4

## Proposed new skills (all runs)

- Looker: 6
- Dataflow: 6
- Design Patterns: 6
- Pub/Sub: 6
- Triton: 5
- JSON: 4
- Agile Methods: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.924   0.964   0.944      0.928   1.000   1.000
Berlin             15   0.940   0.919   0.929      0.956   0.978   0.978
Frankfurt          13   0.947   0.918   0.932      0.872   1.000   1.000
New York           13   0.950   0.939   0.945      0.949   1.000   0.949
San Francisco      10   0.969   0.833   0.896      1.000   1.000   0.900
all of them        74   0.938   0.929   0.934      0.937   0.995   0.972
```
