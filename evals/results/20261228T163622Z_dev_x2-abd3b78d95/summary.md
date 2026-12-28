# Eval 20261228T163622Z_dev_x2-abd3b78d95

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-abd3b78d95`, taxonomy v19, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.923 | 0.922 | 0.925 |
| recall | 0.927 | 0.925 | 0.930 |
| f1 | 0.925 | 0.924 | 0.926 |
| requirement_accuracy | 0.940 | 0.939 | 0.941 |
| seniority_accuracy | 0.932 | 0.923 | 0.936 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 1.000 | 1.000 | 1.000 |
| production_accuracy | 0.847 | 0.833 | 0.875 |
| production_signal_agreement | 0.896 | 0.800 | 1.000 |
| grounding_accuracy | 0.998 | 0.997 | 0.999 |
| group_f1 | 0.849 | 0.796 | 0.893 |
| rank_spearman | 0.950 | 0.948 | 0.954 |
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

Errors in run 1: 2

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | cloud |
| 7 | cloud | software-engineering |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 22
- software-engineering: 19
- agents: 10
- mlops: 9
- cloud: 7
- backend-development: 6
- frontend-development: 6
- model-development: 6
- cybersecurity: 6
- data-privacy-and-security: 5
- evaluation: 5
- data-engineering: 5
- ml-engineering: 4
- llms: 4
- observability: 4

## Most-frequent extras (all runs)

- ai-ml: 34
- apis: 28
- testing: 15
- software-engineering: 12
- observability: 9
- ai-deployment: 8
- data-engineering: 8
- data-pipelines: 7
- tool-calling: 7
- access-control: 6
- ai-governance: 6
- data-privacy-and-security: 6
- context-engineering: 6
- machine-learning: 6
- ai-developer-tooling: 6

## Proposed new skills (all runs)

- Looker: 6
- Agile Methods: 6
- Dataflow: 6
- Triton: 5
- Pub/Sub: 5
- JSON: 4
- Design Patterns: 4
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
not recorded       27   0.908   0.951   0.929      0.951   1.000   1.000
Berlin             15   0.907   0.909   0.908      0.978   1.000   1.000
Frankfurt          13   0.942   0.922   0.932      0.821   1.000   1.000
New York           13   0.943   0.951   0.947      0.949   1.000   1.000
San Francisco      10   0.977   0.863   0.916      0.933   1.000   1.000
all of them        78   0.923   0.927   0.925      0.932   1.000   1.000
```
