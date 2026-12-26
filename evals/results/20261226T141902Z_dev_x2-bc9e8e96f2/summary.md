# Eval 20261226T141902Z_dev_x2-bc9e8e96f2

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-bc9e8e96f2`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.948 | 0.944 | 0.951 |
| recall | 0.927 | 0.920 | 0.933 |
| f1 | 0.937 | 0.934 | 0.942 |
| requirement_accuracy | 0.951 | 0.948 | 0.955 |
| seniority_accuracy | 0.950 | 0.932 | 0.959 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.977 | 0.972 | 0.986 |
| production_accuracy | 0.833 | 0.800 | 0.850 |
| production_signal_agreement | 0.792 | 0.750 | 0.875 |
| grounding_accuracy | 0.997 | 0.995 | 0.998 |
| group_f1 | 0.882 | 0.851 | 0.916 |
| rank_spearman | 0.966 | 0.964 | 0.968 |
| top10_overlap | 0.867 | 0.800 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.700 | 0.875 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 0.889 | 0.727 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 1 | 0 |
| none | 3 | 0 | 8 |

Signal agreement where the class was right: 0.875 over 8 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | cloud |
| 5 | evaluation | rag |
| 6 | rag | evaluation |
| 7 | cloud | machine-learning |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | apis | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 34
- agents: 12
- apis: 11
- ai-ml: 7
- model-development: 7
- cybersecurity: 7
- data-privacy-and-security: 6
- backend-development: 6
- frontend-development: 6
- data-engineering: 6
- evaluation: 5
- prompt-engineering: 4
- devops: 4
- software-architecture: 4

## Most-frequent extras (all runs)

- ai-ml: 17
- testing: 14
- observability: 11
- data-engineering: 8
- access-control: 7
- software-engineering: 7
- tool-calling: 6
- context-engineering: 6
- data-pipelines: 5
- ai-deployment: 5
- data-privacy-and-security: 4
- software-architecture: 4
- agents: 4
- cloud: 4
- jupyter-notebooks: 3

## Proposed new skills (all runs)

- Looker: 8
- Triton: 6
- Dataflow: 6
- Pub/Sub: 6
- Hex: 5
- Agile Methods: 4
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Information Retrieval: 3
- Fivetran: 3
- Hightouch: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.941   0.962   0.951      0.928   1.000   1.000
Berlin             15   0.941   0.916   0.928      1.000   1.000   1.000
Frankfurt          13   0.943   0.917   0.930      0.923   1.000   1.000
New York           13   0.971   0.940   0.955      0.923   1.000   0.949
San Francisco      10   0.976   0.826   0.895      1.000   1.000   0.900
all of them        74   0.948   0.927   0.937      0.950   1.000   0.977
```
