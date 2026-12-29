# Eval 20261229T083035Z_dev_x2-029b652215

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-029b652215`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.926 | 0.921 | 0.928 |
| recall | 0.941 | 0.933 | 0.948 |
| f1 | 0.933 | 0.930 | 0.935 |
| requirement_accuracy | 0.939 | 0.936 | 0.942 |
| seniority_accuracy | 0.940 | 0.936 | 0.949 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.996 | 0.987 | 1.000 |
| production_accuracy | 0.833 | 0.792 | 0.875 |
| production_signal_agreement | 0.926 | 0.778 | 1.000 |
| grounding_accuracy | 0.996 | 0.993 | 0.998 |
| group_f1 | 0.853 | 0.823 | 0.910 |
| rank_spearman | 0.966 | 0.957 | 0.972 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.750 | 0.900 |
| nice_to_have | 1 | — | 0.000 |
| none | 13 | 0.833 | 0.769 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 9 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 3 | 0 | 10 |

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
| 6 | rag | machine-learning |
| 7 | cloud | software-engineering |
| 8 | machine-learning | cloud |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 26
- ai-deployment: 22
- agents: 10
- mlops: 7
- ai-ml: 6
- observability: 6
- backend-development: 6
- model-development: 6
- cloud: 6
- cybersecurity: 6
- llms: 5
- data-privacy-and-security: 5
- frontend-development: 5
- evaluation: 5
- software-architecture: 5

## Most-frequent extras (all runs)

- ai-ml: 34
- apis: 27
- testing: 12
- software-engineering: 10
- observability: 10
- machine-learning: 9
- ai-deployment: 9
- data-engineering: 8
- data-privacy-and-security: 7
- tool-calling: 7
- context-engineering: 6
- access-control: 5
- data-pipelines: 5
- ai-developer-tooling: 5
- ai-governance: 4

## Proposed new skills (all runs)

- Triton: 6
- Hex: 5
- Claude: 5
- Design Patterns: 5
- Clustering: 4
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Hightouch: 3
- lm-evaluation-harness: 3
- Verifiers: 3
- Cluster Computing: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.905   0.980   0.941      0.938   1.000   1.000
Berlin             15   0.930   0.921   0.926      0.978   1.000   1.000
Frankfurt          13   0.939   0.903   0.920      0.846   1.000   1.000
New York           13   0.931   0.947   0.939      1.000   1.000   0.974
San Francisco      10   0.981   0.883   0.930      0.933   1.000   1.000
all of them        78   0.925   0.941   0.933      0.940   1.000   0.996
```
