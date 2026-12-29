# Eval 20261229T070746Z_dev_x2-e3a8b2c278

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-e3a8b2c278`, taxonomy v22, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.928 | 0.926 | 0.929 |
| recall | 0.940 | 0.940 | 0.941 |
| f1 | 0.934 | 0.933 | 0.935 |
| requirement_accuracy | 0.940 | 0.938 | 0.942 |
| seniority_accuracy | 0.949 | 0.949 | 0.949 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.991 | 0.987 | 1.000 |
| production_accuracy | 0.861 | 0.792 | 0.917 |
| production_signal_agreement | 0.899 | 0.889 | 0.909 |
| grounding_accuracy | 0.998 | 0.996 | 0.998 |
| group_f1 | 0.863 | 0.862 | 0.863 |
| rank_spearman | 0.959 | 0.955 | 0.964 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.769 | 1.000 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 13 | 1.000 | 0.769 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 10 | 0 | 0 |
| nice_to_have | 0 | 1 | 0 |
| none | 3 | 0 | 10 |

Signal agreement where the class was right: 0.909 over 11 Goldens.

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
| 7 | cloud | software-engineering |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 27
- ai-deployment: 22
- agents: 11
- ai-ml: 9
- cybersecurity: 8
- cloud: 8
- frontend-development: 6
- data-privacy-and-security: 6
- backend-development: 6
- apis: 5
- evaluation: 4
- mlops: 4
- model-development: 4
- agent-state-management: 4
- software-architecture: 4

## Most-frequent extras (all runs)

- apis: 29
- ai-ml: 25
- testing: 15
- ai-deployment: 10
- data-privacy-and-security: 9
- observability: 9
- ai-governance: 8
- software-engineering: 7
- tool-calling: 7
- data-engineering: 7
- machine-learning: 7
- access-control: 6
- data-pipelines: 6
- software-architecture: 6
- context-engineering: 6

## Proposed new skills (all runs)

- Triton: 6
- Hex: 6
- Dataflow: 6
- Claude: 5
- SAFe: 5
- Scrum: 5
- Design Patterns: 4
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
not recorded       27   0.915   0.971   0.942      0.926   1.000   1.000
Berlin             15   0.921   0.928   0.924      1.000   1.000   1.000
Frankfurt          13   0.940   0.912   0.926      0.872   1.000   1.000
New York           13   0.930   0.940   0.935      0.974   1.000   0.949
San Francisco      10   0.978   0.892   0.933      1.000   1.000   1.000
all of them        78   0.928   0.940   0.934      0.949   1.000   0.991
```
