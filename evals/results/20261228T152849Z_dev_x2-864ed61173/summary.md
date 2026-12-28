# Eval 20261228T152849Z_dev_x2-864ed61173

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-864ed61173`, taxonomy v18, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.929 | 0.928 | 0.929 |
| recall | 0.932 | 0.926 | 0.935 |
| f1 | 0.930 | 0.927 | 0.932 |
| requirement_accuracy | 0.942 | 0.942 | 0.942 |
| seniority_accuracy | 0.944 | 0.936 | 0.962 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.973 | 0.973 | 0.973 |
| production_accuracy | 0.903 | 0.875 | 0.917 |
| production_signal_agreement | 0.933 | 0.800 | 1.000 |
| grounding_accuracy | 0.996 | 0.994 | 0.998 |
| group_f1 | 0.876 | 0.868 | 0.883 |
| rank_spearman | 0.962 | 0.957 | 0.967 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.818 | 0.900 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 13 | 0.917 | 0.846 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 9 | 0 | 1 |
| nice_to_have | 0 | 1 | 0 |
| none | 2 | 0 | 11 |

Signal agreement where the class was right: 1.000 over 10 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | machine-learning |
| 7 | cloud | cloud |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | ci-cd | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 36
- software-engineering: 30
- agents: 12
- model-development: 9
- ai-ml: 7
- cloud: 7
- machine-learning: 6
- backend-development: 6
- cybersecurity: 6
- data-engineering: 6
- llms: 5
- data-privacy-and-security: 5
- frontend-development: 5
- software-architecture: 5
- deep-learning: 4

## Most-frequent extras (all runs)

- apis: 29
- ai-ml: 26
- testing: 15
- software-engineering: 11
- observability: 9
- ai-deployment: 9
- tool-calling: 9
- data-engineering: 9
- ai-governance: 8
- data-privacy-and-security: 7
- context-engineering: 6
- ai-developer-tooling: 6
- data-pipelines: 5
- ci-cd: 5
- machine-learning: 4

## Proposed new skills (all runs)

- Looker: 9
- Hex: 6
- Dataflow: 5
- Design Patterns: 5
- Pub/Sub: 5
- Triton: 4
- Claude: 4
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Information Retrieval: 3
- Fivetran: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.917   0.962   0.939      0.926   1.000   1.000
Berlin             15   0.921   0.914   0.918      1.000   1.000   1.000
Frankfurt          13   0.936   0.920   0.928      0.923   1.000   1.000
New York           13   0.932   0.948   0.940      0.974   1.000   0.923
San Francisco      10   0.983   0.857   0.916      0.900   1.000   0.900
all of them        78   0.929   0.932   0.930      0.944   1.000   0.973
```
