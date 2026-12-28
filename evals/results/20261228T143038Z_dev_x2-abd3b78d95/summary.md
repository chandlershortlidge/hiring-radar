# Eval 20261228T143038Z_dev_x2-abd3b78d95

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-abd3b78d95`, taxonomy v19, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.927 | 0.922 | 0.931 |
| recall | 0.937 | 0.925 | 0.950 |
| f1 | 0.932 | 0.926 | 0.941 |
| requirement_accuracy | 0.954 | 0.953 | 0.956 |
| seniority_accuracy | 0.950 | 0.946 | 0.959 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.817 | 0.800 | 0.850 |
| production_signal_agreement | 0.875 | 0.750 | 1.000 |
| grounding_accuracy | 0.995 | 0.995 | 0.996 |
| group_f1 | 0.843 | 0.835 | 0.852 |
| rank_spearman | 0.953 | 0.949 | 0.958 |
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

Signal agreement where the class was right: 1.000 over 7 Goldens.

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

- ai-deployment: 25
- software-engineering: 22
- agents: 10
- mlops: 9
- data-privacy-and-security: 6
- backend-development: 6
- frontend-development: 6
- observability: 6
- model-development: 6
- cloud: 6
- cybersecurity: 5
- data-engineering: 5
- testing: 4
- machine-learning: 4
- networking: 4

## Most-frequent extras (all runs)

- ai-ml: 29
- apis: 27
- testing: 15
- software-engineering: 12
- observability: 9
- ai-deployment: 9
- machine-learning: 8
- access-control: 8
- ai-governance: 8
- data-engineering: 7
- data-pipelines: 6
- data-privacy-and-security: 6
- tool-calling: 6
- context-engineering: 6
- webhooks: 4

## Proposed new skills (all runs)

- Looker: 8
- Design Patterns: 6
- Triton: 5
- Hex: 5
- Dataflow: 5
- Pub/Sub: 5
- SAFe: 4
- Scrum: 4
- AI Alignment: 4
- JSON: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.917   0.973   0.944      0.942   1.000   1.000
Berlin             15   0.914   0.919   0.917      1.000   1.000   1.000
Frankfurt          13   0.942   0.920   0.931      0.897   1.000   1.000
New York           13   0.932   0.954   0.943      0.949   1.000   0.923
San Francisco      10   0.970   0.863   0.913      0.967   1.000   0.900
all of them        74   0.927   0.937   0.932      0.950   1.000   0.972
```
