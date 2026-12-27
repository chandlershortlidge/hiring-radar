# Eval 20261227T211117Z_dev_x2-c6bf156c03

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-c6bf156c03`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.944 | 0.938 | 0.950 |
| recall | 0.926 | 0.922 | 0.930 |
| f1 | 0.935 | 0.932 | 0.937 |
| requirement_accuracy | 0.956 | 0.956 | 0.957 |
| seniority_accuracy | 0.923 | 0.892 | 0.946 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.967 | 0.958 | 0.972 |
| production_accuracy | 0.850 | 0.800 | 0.900 |
| production_signal_agreement | 0.917 | 0.875 | 1.000 |
| grounding_accuracy | 0.997 | 0.996 | 0.998 |
| group_f1 | 0.826 | 0.794 | 0.841 |
| rank_spearman | 0.961 | 0.959 | 0.963 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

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

Signal agreement where the class was right: 0.875 over 8 Goldens.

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
| 7 | cloud | aws |
| 8 | machine-learning | ci-cd |
| 9 | aws | machine-learning |
| 10 | ci-cd | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 45
- software-engineering: 32
- agents: 9
- frontend-development: 7
- cybersecurity: 7
- ai-ml: 6
- machine-learning: 6
- backend-development: 6
- model-development: 6
- llms: 5
- data-privacy-and-security: 5
- ai-infrastructure: 5
- software-architecture: 5
- networking: 4
- model-serving: 4

## Most-frequent extras (all runs)

- apis: 27
- ai-ml: 19
- testing: 14
- observability: 8
- data-engineering: 8
- ai-deployment: 7
- software-engineering: 7
- data-pipelines: 6
- tool-calling: 6
- context-engineering: 6
- mlops: 5
- access-control: 4
- jupyter-notebooks: 3
- data-privacy-and-security: 3
- chain-of-thought: 3

## Proposed new skills (all runs)

- Looker: 7
- JSON: 6
- Dataflow: 6
- Pub/Sub: 6
- Triton: 5
- Design Patterns: 5
- Hex: 4
- SAFe: 4
- Scrum: 4
- Voicebots: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.935   0.959   0.947      0.913   1.000   1.000
Berlin             15   0.941   0.905   0.923      0.978   1.000   1.000
Frankfurt          13   0.952   0.931   0.942      0.872   1.000   0.974
New York           13   0.945   0.942   0.943      0.897   1.000   0.923
San Francisco      10   0.973   0.830   0.896      0.967   1.000   0.900
all of them        74   0.944   0.926   0.935      0.923   1.000   0.967
```
