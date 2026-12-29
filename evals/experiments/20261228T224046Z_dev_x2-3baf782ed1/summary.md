# Eval 20261228T224046Z_dev_x2-3baf782ed1

- split: `dev`, goldens: 78, repeats: 5
- model: `claude-haiku-5-5`, extractor: `x2-3baf782ed1`, taxonomy v22, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.933 | 0.930 | 0.937 |
| recall | 0.942 | 0.935 | 0.947 |
| f1 | 0.938 | 0.933 | 0.940 |
| requirement_accuracy | 0.939 | 0.936 | 0.941 |
| seniority_accuracy | 0.941 | 0.923 | 0.974 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.973 | 0.973 | 0.973 |
| production_accuracy | 0.858 | 0.792 | 0.875 |
| production_signal_agreement | 0.869 | 0.667 | 1.000 |
| grounding_accuracy | 0.997 | 0.995 | 0.998 |
| group_f1 | 0.845 | 0.820 | 0.884 |
| rank_spearman | 0.963 | 0.959 | 0.967 |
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

Signal agreement where the class was right: 1.000 over 10 Goldens.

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

- software-engineering: 42
- ai-deployment: 36
- agents: 18
- backend-development: 11
- mlops: 10
- cloud: 10
- model-development: 9
- cybersecurity: 9
- data-privacy-and-security: 8
- frontend-development: 8
- llms: 8
- evaluation: 8
- testing: 7
- observability: 7
- software-architecture: 7

## Most-frequent extras (all runs)

- apis: 44
- ai-ml: 43
- testing: 22
- data-engineering: 14
- observability: 13
- ai-deployment: 12
- software-engineering: 12
- tool-calling: 11
- ai-developer-tooling: 11
- data-pipelines: 10
- context-engineering: 10
- software-architecture: 10
- ai-governance: 9
- access-control: 8
- data-privacy-and-security: 7

## Proposed new skills (all runs)

- Triton: 10
- Claude: 10
- Hex: 9
- Dataflow: 7
- Design Patterns: 7
- Scrum: 6
- Clustering: 6
- Agile Methods: 6
- Data Mining: 5
- ASIC: 5
- CUDA Graphs: 5
- CuTe DSL: 5
- FPGA: 5
- Pallas: 5
- XLA: 5

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.922   0.971   0.946      0.933   1.000   1.000
Berlin             15   0.926   0.926   0.926      0.987   1.000   1.000
Frankfurt          13   0.948   0.918   0.933      0.892   1.000   1.000
New York           13   0.930   0.952   0.941      0.938   1.000   0.923
San Francisco      10   0.979   0.894   0.935      0.960   1.000   0.900
all of them        78   0.933   0.942   0.938      0.941   1.000   0.973
```
