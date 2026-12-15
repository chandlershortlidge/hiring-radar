# Eval 20261215T072053Z_dev_x2-8bb044f7d3

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-8bb044f7d3`, taxonomy v14, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.941 | 0.936 | 0.945 |
| recall | 0.924 | 0.918 | 0.932 |
| f1 | 0.932 | 0.930 | 0.934 |
| requirement_accuracy | 0.947 | 0.939 | 0.954 |
| seniority_accuracy | 0.950 | 0.946 | 0.959 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.986 | 0.972 | 1.000 |
| production_accuracy | 0.850 | 0.800 | 0.900 |
| production_signal_agreement | 1.000 | 1.000 | 1.000 |
| grounding_accuracy | 0.996 | 0.992 | 0.999 |
| group_f1 | 0.857 | 0.836 | 0.883 |
| rank_spearman | 0.961 | 0.954 | 0.968 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.875 | 0.875 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 0.909 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 1 | 0 |
| none | 1 | 0 | 10 |

Signal agreement where the class was right: 1.000 over 8 Goldens.

Errors in run 1: 2

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | software-engineering |
| 6 | rag | cloud |
| 7 | cloud | evaluation |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | apis | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 27
- apis: 11
- ai-ml: 9
- ml-engineering: 8
- agents: 8
- software-architecture: 8
- evaluation: 7
- networking: 7
- model-development: 7
- data-privacy-and-security: 7
- frontend-development: 7
- data-science: 6
- backend-development: 6
- cloud: 6

## Most-frequent extras (all runs)

- ai-ml: 22
- testing: 15
- software-engineering: 10
- data-engineering: 10
- data-privacy-and-security: 9
- observability: 9
- data-pipelines: 8
- machine-learning: 7
- ai-deployment: 6
- tool-calling: 6
- mlops: 6
- context-engineering: 6
- access-control: 6
- transformers: 4
- a-b-testing: 4

## Proposed new skills (all runs)

- Looker: 7
- Triton: 6
- SAFe: 6
- Scrum: 6
- Dataflow: 6
- Design Patterns: 6
- Pub/Sub: 5
- Hex: 4
- JSON: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.920   0.962   0.941      0.913   0.983   0.983
Berlin             15   0.939   0.912   0.925      1.000   1.000   1.000
Frankfurt          13   0.967   0.913   0.939      0.949   1.000   1.000
New York           13   0.965   0.912   0.938      0.923   1.000   0.974
San Francisco      10   0.964   0.848   0.902      1.000   1.000   0.967
all of them        74   0.941   0.924   0.932      0.950   0.995   0.986
```
