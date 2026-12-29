# Eval 20261229T062209Z_dev_x2-e3a8b2c278

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-e3a8b2c278`, taxonomy v22, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.928 | 0.925 | 0.930 |
| recall | 0.939 | 0.939 | 0.940 |
| f1 | 0.934 | 0.933 | 0.935 |
| requirement_accuracy | 0.940 | 0.939 | 0.941 |
| seniority_accuracy | 0.957 | 0.936 | 0.974 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 1.000 | 1.000 | 1.000 |
| production_accuracy | 0.861 | 0.833 | 0.875 |
| production_signal_agreement | 0.896 | 0.800 | 1.000 |
| grounding_accuracy | 0.997 | 0.996 | 0.998 |
| group_f1 | 0.857 | 0.831 | 0.879 |
| rank_spearman | 0.959 | 0.958 | 0.960 |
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

Signal agreement where the class was right: 0.800 over 10 Goldens.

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
| 8 | machine-learning | software-engineering |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 26
- ai-deployment: 21
- agents: 11
- cloud: 8
- mlops: 7
- backend-development: 6
- cybersecurity: 6
- testing: 5
- llms: 5
- ai-ml: 5
- frontend-development: 5
- evaluation: 5
- model-development: 5
- prompt-engineering: 4
- data-privacy-and-security: 4

## Most-frequent extras (all runs)

- ai-ml: 31
- apis: 28
- testing: 16
- observability: 9
- data-engineering: 9
- tool-calling: 8
- ai-governance: 7
- data-privacy-and-security: 7
- ai-deployment: 7
- data-pipelines: 6
- context-engineering: 6
- software-architecture: 6
- software-engineering: 6
- cloud: 5
- ai-developer-tooling: 5

## Proposed new skills (all runs)

- Triton: 6
- JSON: 4
- Voicebots: 4
- Hex: 4
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Experiment Design: 3
- Information Retrieval: 3
- Search Ranking: 3
- Cluster Computing: 3
- Graph Neural Networks: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.921   0.968   0.944      0.963   1.000   1.000
Berlin             15   0.918   0.928   0.923      1.000   1.000   1.000
Frankfurt          13   0.931   0.918   0.924      0.846   1.000   1.000
New York           13   0.933   0.949   0.941      1.000   1.000   1.000
San Francisco      10   0.978   0.877   0.925      0.967   1.000   1.000
all of them        78   0.928   0.939   0.934      0.957   1.000   1.000
```
