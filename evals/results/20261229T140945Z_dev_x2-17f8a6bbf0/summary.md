# Eval 20261229T140945Z_dev_x2-17f8a6bbf0

- split: `dev`, goldens: 105, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-17f8a6bbf0`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.971 | 0.970 | 0.972 |
| recall | 0.948 | 0.946 | 0.951 |
| f1 | 0.960 | 0.958 | 0.961 |
| requirement_accuracy | 0.947 | 0.944 | 0.948 |
| seniority_accuracy | 0.946 | 0.933 | 0.952 |
| german_accuracy | 0.993 | 0.990 | 1.000 |
| degree_accuracy | 0.997 | 0.990 | 1.000 |
| production_accuracy | 0.928 | 0.922 | 0.941 |
| production_signal_agreement | 0.890 | 0.833 | 0.947 |
| grounding_accuracy | 0.995 | 0.992 | 0.996 |
| group_f1 | 0.867 | 0.828 | 0.901 |
| rank_spearman | 0.982 | 0.981 | 0.984 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 21 | 1.000 | 0.857 |
| nice_to_have | 1 | — | 0.000 |
| none | 29 | 0.879 | 1.000 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 18 | 0 | 3 |
| nice_to_have | 0 | 0 | 1 |
| none | 0 | 0 | 29 |

Signal agreement where the class was right: 0.833 over 18 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | software-engineering |
| 4 | cloud | agents |
| 5 | software-engineering | cloud |
| 6 | evaluation | rag |
| 7 | rag | sql |
| 8 | sql | aws |
| 9 | aws | ci-cd |
| 10 | ci-cd | evaluation |

## Most-missed skills (all runs)

- agents: 13
- cloud: 13
- apis: 12
- data-privacy-and-security: 11
- ai-ml: 10
- software-architecture: 10
- model-development: 9
- backend-development: 9
- mlops: 9
- cybersecurity: 9
- testing: 8
- data-science: 7
- evaluation: 6
- model-serving: 5
- frontend-development: 5

## Most-frequent extras (all runs)

- software-engineering: 23
- observability: 10
- ai-governance: 9
- cloud: 9
- data-engineering: 6
- access-control: 5
- data-privacy-and-security: 5
- data-pipelines: 4
- software-architecture: 4
- ai-deployment: 4
- data-science: 4
- relational-databases: 4
- machine-learning: 4
- jupyter-notebooks: 3
- ai-ml: 3

## Proposed new skills (all runs)

- Parquet: 9
- Triton: 6
- ChatGPT: 6
- Informatica: 6
- Avro: 6
- Claude: 5
- Data Contracts: 5
- Workflow Orchestration: 4
- Design Patterns: 4
- Hex: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       52   0.966   0.953   0.959      0.910   0.986   0.993
Berlin             15   0.973   0.955   0.964      1.000   1.000   1.000
New York           15   0.979   0.953   0.966      0.978   1.000   1.000
Frankfurt          13   0.970   0.928   0.949      0.949   1.000   1.000
San Francisco      10   1.000   0.926   0.962      1.000   1.000   1.000
all of them       105   0.971   0.948   0.960      0.946   0.993   0.997
```
