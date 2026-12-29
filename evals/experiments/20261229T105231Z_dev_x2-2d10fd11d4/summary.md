# Eval 20261229T105231Z_dev_x2-2d10fd11d4

- split: `dev`, goldens: 105, repeats: 2
- model: `claude-sonnet-5-5`, extractor: `x2-2d10fd11d4`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.902 | 0.899 | 0.905 |
| recall | 0.950 | 0.949 | 0.950 |
| f1 | 0.925 | 0.924 | 0.927 |
| requirement_accuracy | 0.940 | 0.933 | 0.946 |
| seniority_accuracy | 0.924 | 0.914 | 0.933 |
| german_accuracy | 0.985 | 0.980 | 0.990 |
| degree_accuracy | 0.985 | 0.980 | 0.990 |
| production_accuracy | 0.951 | 0.941 | 0.961 |
| production_signal_agreement | 0.949 | 0.947 | 0.950 |
| grounding_accuracy | 0.999 | 0.999 | 0.999 |
| group_f1 | 0.679 | 0.674 | 0.683 |
| rank_spearman | 0.961 | 0.959 | 0.963 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 21 | 1.000 | 0.905 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 29 | 0.935 | 1.000 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 19 | 0 | 2 |
| nice_to_have | 0 | 1 | 0 |
| none | 0 | 0 | 29 |

Signal agreement where the class was right: 0.950 over 20 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | cloud |
| 4 | cloud | agents |
| 5 | software-engineering | rag |
| 6 | evaluation | software-engineering |
| 7 | rag | ci-cd |
| 8 | sql | evaluation |
| 9 | aws | sql |
| 10 | ci-cd | aws |

## Most-missed skills (all runs)

- ai-deployment: 34
- software-engineering: 17
- ai-ml: 9
- model-development: 7
- data-privacy-and-security: 6
- mlops: 6
- cybersecurity: 6
- evaluation: 4
- data-science: 4
- ml-engineering: 4
- software-architecture: 4
- agents: 3
- apis: 3
- data-engineering: 3
- prompt-engineering: 2

## Most-frequent extras (all runs)

- apis: 26
- ai-ml: 12
- observability: 12
- testing: 10
- data-pipelines: 10
- data-engineering: 10
- relational-databases: 10
- software-engineering: 9
- cloud: 9
- tool-calling: 8
- ai-developer-tooling: 8
- forecasting: 7
- machine-learning: 6
- software-architecture: 6
- ci-cd: 6

## Proposed new skills (all runs)

- Informatica: 6
- Parquet: 6
- Triton: 4
- Hex: 4
- Vertex AI Agent Builder: 3
- Avro: 3
- ASIC: 2
- CUDA Graphs: 2
- CuTe DSL: 2
- FPGA: 2
- Pallas: 2
- XLA: 2
- Hightouch: 2
- Omni: 2
- Sigma: 2

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       52   0.895   0.968   0.930      0.913   0.969   1.000
Berlin             15   0.917   0.939   0.928      1.000   1.000   1.000
New York           15   0.895   0.925   0.910      0.933   1.000   0.933
Frankfurt          13   0.889   0.940   0.914      0.885   1.000   1.000
San Francisco      10   0.950   0.889   0.918      0.900   1.000   0.950
all of them       105   0.902   0.950   0.925      0.924   0.985   0.985
```
