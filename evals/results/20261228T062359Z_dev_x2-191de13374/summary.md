# Eval 20261228T062359Z_dev_x2-191de13374

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-191de13374`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.941 | 0.937 | 0.943 |
| recall | 0.935 | 0.931 | 0.938 |
| f1 | 0.938 | 0.937 | 0.939 |
| requirement_accuracy | 0.953 | 0.952 | 0.956 |
| seniority_accuracy | 0.932 | 0.905 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.833 | 0.800 | 0.850 |
| production_signal_agreement | 0.952 | 0.857 | 1.000 |
| grounding_accuracy | 0.998 | 0.995 | 0.999 |
| group_f1 | 0.819 | 0.749 | 0.857 |
| rank_spearman | 0.970 | 0.969 | 0.972 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.778 | 0.875 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.818 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 0.857 over 7 Goldens.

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
| 7 | cloud | software-engineering |
| 8 | machine-learning | machine-learning |
| 9 | aws | ci-cd |
| 10 | ci-cd | aws |

## Most-missed skills (all runs)

- ai-deployment: 40
- software-engineering: 28
- agents: 9
- model-development: 8
- cybersecurity: 8
- cloud: 7
- ai-ml: 7
- backend-development: 6
- testing: 5
- frontend-development: 5
- mlops: 5
- data-engineering: 5
- machine-learning: 4
- ml-engineering: 4
- data-privacy-and-security: 4

## Most-frequent extras (all runs)

- apis: 27
- ai-ml: 18
- testing: 14
- software-engineering: 9
- observability: 9
- data-privacy-and-security: 7
- ai-deployment: 7
- data-engineering: 7
- tool-calling: 6
- context-engineering: 6
- access-control: 5
- data-pipelines: 5
- machine-learning: 4
- chain-of-thought: 4
- ci-cd: 4

## Proposed new skills (all runs)

- Looker: 7
- Triton: 6
- JSON: 5
- Design Patterns: 5
- Hex: 4
- SAFe: 4
- Scrum: 4
- Google Pub/Sub: 4
- Data Mining: 3
- ASIC: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.922   0.970   0.946      0.928   1.000   1.000
Berlin             15   0.941   0.929   0.935      1.000   1.000   1.000
Frankfurt          13   0.955   0.912   0.933      0.923   1.000   1.000
New York           13   0.956   0.942   0.949      0.872   1.000   0.923
San Francisco      10   0.980   0.851   0.911      0.933   1.000   0.900
all of them        74   0.941   0.935   0.938      0.932   1.000   0.972
```
