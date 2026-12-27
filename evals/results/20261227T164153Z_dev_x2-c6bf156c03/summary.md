# Eval 20261227T164153Z_dev_x2-c6bf156c03

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-c6bf156c03`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.945 | 0.945 | 0.945 |
| recall | 0.921 | 0.920 | 0.922 |
| f1 | 0.933 | 0.932 | 0.933 |
| requirement_accuracy | 0.952 | 0.949 | 0.956 |
| seniority_accuracy | 0.950 | 0.946 | 0.959 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.867 | 0.800 | 0.950 |
| production_signal_agreement | 0.921 | 0.875 | 1.000 |
| grounding_accuracy | 0.997 | 0.995 | 0.999 |
| group_f1 | 0.829 | 0.773 | 0.864 |
| rank_spearman | 0.966 | 0.960 | 0.973 |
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

Signal agreement where the class was right: 1.000 over 8 Goldens.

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
| 7 | cloud | aws |
| 8 | machine-learning | ci-cd |
| 9 | aws | machine-learning |
| 10 | apis | testing |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 36
- agents: 12
- apis: 11
- ai-ml: 9
- cloud: 8
- backend-development: 8
- machine-learning: 7
- model-development: 7
- frontend-development: 7
- cybersecurity: 7
- data-privacy-and-security: 5
- data-engineering: 5
- prompt-engineering: 4
- networking: 4

## Most-frequent extras (all runs)

- ai-ml: 22
- testing: 17
- observability: 12
- ai-deployment: 8
- software-engineering: 7
- access-control: 6
- data-pipelines: 6
- data-privacy-and-security: 6
- tool-calling: 6
- data-engineering: 6
- context-engineering: 6
- ci-cd: 4
- cloud: 4
- jupyter-notebooks: 3
- aws-s3: 3

## Proposed new skills (all runs)

- Looker: 8
- Triton: 5
- Hex: 5
- Dataflow: 5
- Pub/Sub: 5
- AWS ECS: 3
- AWS Lambda: 3
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.937   0.952   0.944      0.942   1.000   1.000
Berlin             15   0.943   0.906   0.924      1.000   1.000   1.000
Frankfurt          13   0.935   0.921   0.928      0.923   1.000   1.000
New York           13   0.959   0.937   0.948      0.923   1.000   0.923
San Francisco      10   0.983   0.823   0.896      0.967   1.000   0.900
all of them        74   0.945   0.921   0.933      0.950   1.000   0.972
```
