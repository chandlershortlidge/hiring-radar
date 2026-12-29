# Eval 20261229T152601Z_dev_x2-17f8a6bbf0

- split: `dev`, goldens: 105, repeats: 5
- model: `claude-haiku-5-5`, extractor: `x2-17f8a6bbf0`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.971 | 0.969 | 0.972 |
| recall | 0.941 | 0.925 | 0.949 |
| f1 | 0.956 | 0.946 | 0.960 |
| requirement_accuracy | 0.950 | 0.947 | 0.954 |
| seniority_accuracy | 0.950 | 0.943 | 0.962 |
| german_accuracy | 0.992 | 0.990 | 1.000 |
| degree_accuracy | 0.992 | 0.980 | 1.000 |
| production_accuracy | 0.933 | 0.902 | 0.941 |
| production_signal_agreement | 0.903 | 0.882 | 0.947 |
| grounding_accuracy | 0.998 | 0.997 | 0.999 |
| group_f1 | 0.896 | 0.868 | 0.919 |
| rank_spearman | 0.980 | 0.971 | 0.985 |
| top10_overlap | 0.960 | 0.900 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 21 | 1.000 | 0.857 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 29 | 0.906 | 1.000 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 18 | 0 | 3 |
| nice_to_have | 0 | 1 | 0 |
| none | 0 | 0 | 29 |

Signal agreement where the class was right: 0.895 over 19 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | software-engineering |
| 4 | cloud | cloud |
| 5 | software-engineering | agents |
| 6 | evaluation | rag |
| 7 | rag | sql |
| 8 | sql | ci-cd |
| 9 | aws | evaluation |
| 10 | ci-cd | aws |

## Most-missed skills (all runs)

- agents: 29
- cloud: 26
- evaluation: 21
- apis: 19
- mlops: 18
- ai-ml: 16
- software-architecture: 16
- cybersecurity: 16
- data-privacy-and-security: 15
- backend-development: 14
- testing: 12
- data-pipelines: 12
- ai-deployment: 11
- model-development: 10
- llms: 9

## Most-frequent extras (all runs)

- software-engineering: 30
- observability: 16
- ai-governance: 16
- cloud: 12
- data-engineering: 10
- data-privacy-and-security: 8
- ai-deployment: 8
- access-control: 8
- relational-databases: 8
- machine-learning: 7
- jupyter-notebooks: 5
- ci-cd: 5
- testing: 5
- transformers: 5
- feature-stores: 5

## Proposed new skills (all runs)

- Parquet: 15
- ChatGPT: 10
- Avro: 10
- Design Patterns: 9
- Informatica: 9
- Claude: 8
- Triton: 7
- Hex: 6
- Workflow Orchestration: 6
- Data Mining: 5
- ASIC: 5
- CUDA Graphs: 5
- CuTe DSL: 5
- FPGA: 5
- Pallas: 5

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       52   0.967   0.940   0.953      0.935   0.984   0.988
Berlin             15   0.977   0.956   0.966      1.000   1.000   1.000
New York           15   0.971   0.951   0.961      1.000   1.000   0.987
Frankfurt          13   0.969   0.934   0.951      0.877   1.000   1.000
San Francisco      10   0.993   0.920   0.955      0.980   1.000   1.000
all of them       105   0.971   0.941   0.956      0.950   0.992   0.992
```
