# Eval 20261220T061144Z_dev_x2-50cf16a3e1

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-50cf16a3e1`, taxonomy v14, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.946 | 0.942 | 0.949 |
| recall | 0.925 | 0.924 | 0.925 |
| f1 | 0.935 | 0.934 | 0.936 |
| requirement_accuracy | 0.951 | 0.948 | 0.954 |
| seniority_accuracy | 0.950 | 0.946 | 0.959 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.967 | 0.958 | 0.972 |
| production_accuracy | 0.867 | 0.800 | 0.950 |
| production_signal_agreement | 0.915 | 0.857 | 1.000 |
| grounding_accuracy | 0.996 | 0.993 | 0.999 |
| group_f1 | 0.891 | 0.873 | 0.900 |
| rank_spearman | 0.964 | 0.959 | 0.967 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.875 | 0.875 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.833 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 1 | 0 | 10 |

Signal agreement where the class was right: 0.857 over 7 Goldens.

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
| 7 | cloud | ci-cd |
| 8 | machine-learning | cloud |
| 9 | aws | aws |
| 10 | apis | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 40
- software-engineering: 33
- apis: 12
- agents: 11
- ai-ml: 9
- cloud: 8
- machine-learning: 7
- backend-development: 7
- model-development: 7
- explainable-ai: 6
- cybersecurity: 6
- llms: 5
- mlops: 5
- data-engineering: 5
- prompt-engineering: 4

## Most-frequent extras (all runs)

- ai-ml: 16
- testing: 16
- observability: 12
- data-privacy-and-security: 8
- data-engineering: 7
- ai-deployment: 6
- tool-calling: 6
- context-engineering: 6
- software-engineering: 5
- access-control: 5
- data-pipelines: 5
- chain-of-thought: 4
- ci-cd: 4
- jupyter-notebooks: 3
- aws-s3: 3

## Proposed new skills (all runs)

- Looker: 9
- Triton: 6
- Hex: 6
- Dataflow: 6
- Pub/Sub: 6
- JSON: 4
- Design Patterns: 4
- Agile Methods: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.937   0.964   0.950      0.928   1.000   1.000
Berlin             15   0.946   0.908   0.926      1.000   1.000   1.000
Frankfurt          13   0.936   0.905   0.920      0.949   0.974   1.000
New York           13   0.962   0.943   0.953      0.897   1.000   0.897
San Francisco      10   0.980   0.832   0.900      1.000   1.000   0.900
all of them        74   0.946   0.925   0.935      0.950   0.995   0.967
```
