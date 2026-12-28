# Eval 20261228T143837Z_dev_x2-864ed61173

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-864ed61173`, taxonomy v18, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.927 | 0.925 | 0.929 |
| recall | 0.935 | 0.928 | 0.941 |
| f1 | 0.931 | 0.926 | 0.935 |
| requirement_accuracy | 0.941 | 0.939 | 0.942 |
| seniority_accuracy | 0.932 | 0.910 | 0.949 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.973 | 0.973 | 0.973 |
| production_accuracy | 0.861 | 0.833 | 0.875 |
| production_signal_agreement | 0.859 | 0.800 | 0.889 |
| grounding_accuracy | 0.998 | 0.997 | 0.999 |
| group_f1 | 0.845 | 0.831 | 0.869 |
| rank_spearman | 0.958 | 0.956 | 0.962 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.800 | 0.800 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 13 | 0.846 | 0.846 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 2 |
| nice_to_have | 0 | 1 | 0 |
| none | 2 | 0 | 11 |

Signal agreement where the class was right: 0.889 over 9 Goldens.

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
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 37
- software-engineering: 31
- model-development: 9
- agents: 8
- cloud: 8
- machine-learning: 6
- llms: 6
- backend-development: 6
- cybersecurity: 6
- data-engineering: 6
- data-privacy-and-security: 5
- ai-ml: 5
- mlops: 5
- frontend-development: 4
- software-architecture: 4

## Most-frequent extras (all runs)

- apis: 27
- ai-ml: 24
- testing: 15
- software-engineering: 11
- ai-governance: 9
- observability: 9
- data-privacy-and-security: 8
- data-engineering: 8
- access-control: 7
- ai-developer-tooling: 7
- tool-calling: 7
- ai-deployment: 6
- context-engineering: 6
- data-pipelines: 5
- machine-learning: 5

## Proposed new skills (all runs)

- Looker: 7
- Agile Methods: 7
- Dataflow: 6
- Pub/Sub: 6
- Triton: 4
- Hex: 4
- Claude: 4
- Clustering: 4
- Design Patterns: 4
- SAFe: 4
- Scrum: 4
- AWS Lambda: 3
- Data Mining: 3
- ASIC: 3
- CuTe DSL: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.916   0.980   0.947      0.963   1.000   1.000
Berlin             15   0.926   0.913   0.919      0.933   1.000   1.000
Frankfurt          13   0.941   0.912   0.926      0.897   1.000   1.000
New York           13   0.921   0.951   0.936      0.974   1.000   0.923
San Francisco      10   0.966   0.833   0.895      0.833   1.000   0.900
all of them        78   0.927   0.935   0.931      0.932   1.000   0.973
```
