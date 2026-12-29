# Eval 20261229T072623Z_dev_x2-435c989186

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-435c989186`, taxonomy v23, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.924 | 0.921 | 0.926 |
| recall | 0.947 | 0.945 | 0.949 |
| f1 | 0.935 | 0.935 | 0.935 |
| requirement_accuracy | 0.943 | 0.942 | 0.944 |
| seniority_accuracy | 0.944 | 0.936 | 0.949 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 1.000 | 1.000 | 1.000 |
| production_accuracy | 0.889 | 0.833 | 0.958 |
| production_signal_agreement | 0.859 | 0.778 | 0.900 |
| grounding_accuracy | 0.995 | 0.994 | 0.996 |
| group_f1 | 0.861 | 0.854 | 0.866 |
| rank_spearman | 0.963 | 0.960 | 0.965 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.818 | 0.900 |
| nice_to_have | 1 | — | 0.000 |
| none | 13 | 0.846 | 0.846 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 9 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 11 |

Signal agreement where the class was right: 0.778 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | software-engineering |
| 6 | rag | evaluation |
| 7 | cloud | machine-learning |
| 8 | machine-learning | cloud |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 24
- ai-deployment: 22
- cloud: 10
- agents: 6
- backend-development: 6
- frontend-development: 6
- cybersecurity: 6
- data-privacy-and-security: 5
- software-architecture: 5
- mlops: 5
- observability: 5
- networking: 4
- llms: 4
- prompt-engineering: 3
- ml-engineering: 3

## Most-frequent extras (all runs)

- ai-ml: 36
- apis: 26
- software-engineering: 16
- testing: 16
- data-engineering: 9
- observability: 8
- ai-deployment: 8
- tool-calling: 7
- ai-developer-tooling: 7
- data-pipelines: 6
- context-engineering: 6
- machine-learning: 5
- software-architecture: 5
- relational-databases: 5
- data-privacy-and-security: 4

## Proposed new skills (all runs)

- Triton: 6
- Hex: 5
- Voicebots: 4
- Design Patterns: 4
- Scrum: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Cluster Computing: 3
- Graph Neural Networks: 3
- Sequence Models: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.909   0.980   0.943      0.901   1.000   1.000
Berlin             15   0.918   0.924   0.921      1.000   1.000   1.000
Frankfurt          13   0.938   0.928   0.933      0.897   1.000   1.000
New York           13   0.926   0.949   0.937      0.974   1.000   1.000
San Francisco      10   0.978   0.897   0.936      1.000   1.000   1.000
all of them        78   0.924   0.947   0.935      0.944   1.000   1.000
```
