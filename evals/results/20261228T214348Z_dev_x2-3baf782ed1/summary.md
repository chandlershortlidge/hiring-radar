# Eval 20261228T214348Z_dev_x2-3baf782ed1

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-3baf782ed1`, taxonomy v22, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.930 | 0.926 | 0.935 |
| recall | 0.942 | 0.936 | 0.945 |
| f1 | 0.936 | 0.935 | 0.937 |
| requirement_accuracy | 0.940 | 0.939 | 0.942 |
| seniority_accuracy | 0.962 | 0.936 | 0.987 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.978 | 0.973 | 0.987 |
| production_accuracy | 0.875 | 0.875 | 0.875 |
| production_signal_agreement | 0.867 | 0.800 | 1.000 |
| grounding_accuracy | 0.997 | 0.994 | 0.999 |
| group_f1 | 0.836 | 0.811 | 0.864 |
| rank_spearman | 0.964 | 0.962 | 0.967 |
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

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | software-engineering |
| 6 | rag | evaluation |
| 7 | cloud | cloud |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 23
- ai-deployment: 21
- agents: 10
- ai-ml: 8
- cloud: 8
- evaluation: 6
- machine-learning: 6
- model-development: 6
- backend-development: 6
- cybersecurity: 6
- testing: 5
- data-privacy-and-security: 5
- frontend-development: 5
- mlops: 5
- software-architecture: 4

## Most-frequent extras (all runs)

- ai-ml: 32
- apis: 27
- testing: 11
- data-engineering: 9
- ai-deployment: 8
- observability: 8
- ai-governance: 7
- tool-calling: 7
- machine-learning: 6
- software-engineering: 6
- data-pipelines: 6
- data-privacy-and-security: 6
- software-architecture: 6
- context-engineering: 6
- ai-developer-tooling: 6

## Proposed new skills (all runs)

- JSON: 5
- Dataflow: 5
- Triton: 4
- SAFe: 4
- Scrum: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Cluster Computing: 3
- Graph Neural Networks: 3
- Sequence Models: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.919   0.965   0.941      0.988   1.000   1.000
Berlin             15   0.926   0.929   0.927      0.978   1.000   1.000
Frankfurt          13   0.938   0.922   0.930      0.897   1.000   1.000
New York           13   0.939   0.957   0.948      0.949   1.000   0.949
San Francisco      10   0.969   0.892   0.929      0.967   1.000   0.900
all of them        78   0.930   0.942   0.936      0.962   1.000   0.978
```
