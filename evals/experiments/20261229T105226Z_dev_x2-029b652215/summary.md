# Eval 20261229T105226Z_dev_x2-029b652215

- split: `dev`, goldens: 105, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-029b652215`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.939 | 0.936 | 0.941 |
| recall | 0.928 | 0.925 | 0.932 |
| f1 | 0.934 | 0.932 | 0.936 |
| requirement_accuracy | 0.947 | 0.945 | 0.950 |
| seniority_accuracy | 0.946 | 0.943 | 0.952 |
| german_accuracy | 0.987 | 0.971 | 1.000 |
| degree_accuracy | 0.993 | 0.990 | 1.000 |
| production_accuracy | 0.902 | 0.863 | 0.922 |
| production_signal_agreement | 0.918 | 0.850 | 0.952 |
| grounding_accuracy | 0.996 | 0.994 | 0.997 |
| group_f1 | 0.902 | 0.874 | 0.927 |
| rank_spearman | 0.977 | 0.975 | 0.981 |
| top10_overlap | 0.967 | 0.900 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 21 | 0.800 | 0.952 |
| nice_to_have | 1 | — | 0.000 |
| none | 29 | 0.923 | 0.828 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 20 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 5 | 0 | 24 |

Signal agreement where the class was right: 0.850 over 20 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | cloud | rag |
| 5 | software-engineering | cloud |
| 6 | evaluation | sql |
| 7 | rag | ci-cd |
| 8 | sql | aws |
| 9 | aws | evaluation |
| 10 | ci-cd | software-engineering |

## Most-missed skills (all runs)

- software-engineering: 37
- ai-deployment: 31
- cloud: 15
- agents: 14
- data-engineering: 13
- data-privacy-and-security: 12
- software-architecture: 12
- observability: 11
- ai-ml: 10
- evaluation: 10
- testing: 9
- backend-development: 9
- data-pipelines: 8
- model-development: 7
- llms: 6

## Most-frequent extras (all runs)

- ai-ml: 44
- apis: 34
- testing: 13
- observability: 10
- software-architecture: 10
- data-engineering: 10
- software-engineering: 8
- ai-deployment: 8
- ai-governance: 8
- machine-learning: 7
- tool-calling: 7
- data-pipelines: 7
- cloud: 7
- context-engineering: 6
- ai-developer-tooling: 6

## Proposed new skills (all runs)

- Parquet: 9
- Informatica: 6
- Avro: 6
- Hex: 5
- ChatGPT: 5
- Triton: 4
- Claude: 4
- Agile Methods: 4
- Design Patterns: 4
- Scrum: 4
- Reranking: 4
- Data contracts: 4
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       52   0.938   0.939   0.938      0.917   0.973   0.993
Berlin             15   0.923   0.915   0.919      1.000   1.000   1.000
New York           15   0.952   0.950   0.951      1.000   1.000   0.978
Frankfurt          13   0.934   0.912   0.923      0.897   1.000   1.000
San Francisco      10   0.981   0.880   0.928      1.000   1.000   1.000
all of them       105   0.939   0.928   0.934      0.946   0.987   0.993
```
