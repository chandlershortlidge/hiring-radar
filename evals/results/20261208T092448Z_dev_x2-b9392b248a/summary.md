# Eval 20261208T092448Z_dev_x2-b9392b248a

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-b9392b248a`, taxonomy v14, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.945 | 0.944 | 0.945 |
| recall | 0.918 | 0.908 | 0.930 |
| f1 | 0.931 | 0.926 | 0.937 |
| requirement_accuracy | 0.949 | 0.948 | 0.950 |
| seniority_accuracy | 0.950 | 0.932 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.991 | 0.986 | 1.000 |
| production_accuracy | 0.883 | 0.850 | 0.900 |
| production_signal_agreement | 0.958 | 0.875 | 1.000 |
| grounding_accuracy | 0.999 | 0.998 | 1.000 |
| group_f1 | 0.871 | 0.847 | 0.897 |
| rank_spearman | 0.959 | 0.954 | 0.962 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.778 | 0.875 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 0.900 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 1 | 0 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 1.000 over 8 Goldens.

Errors in run 1: 0

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | evaluation |
| 5 | evaluation | rag |
| 6 | rag | cloud |
| 7 | cloud | software-engineering |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | apis | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 27
- machine-learning: 13
- apis: 12
- ai-ml: 11
- agents: 10
- ml-engineering: 9
- cloud: 8
- software-architecture: 7
- model-development: 7
- cybersecurity: 6
- data-engineering: 6
- evaluation: 5
- data-science: 5
- deep-learning: 5

## Most-frequent extras (all runs)

- ai-ml: 23
- testing: 18
- software-engineering: 10
- data-privacy-and-security: 9
- observability: 9
- data-engineering: 9
- access-control: 8
- tool-calling: 6
- context-engineering: 6
- ai-deployment: 5
- data-pipelines: 5
- ci-cd: 4
- machine-learning: 4
- azure-ai-foundry: 4
- jupyter-notebooks: 3

## Proposed new skills (all runs)

- Looker: 7
- Dataflow: 6
- Design Patterns: 6
- Pub/Sub: 6
- Triton: 4
- Hex: 4
- Voicebots: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Verifiers: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.929   0.943   0.936      0.899   1.000   1.000
Berlin             15   0.941   0.919   0.930      1.000   1.000   1.000
Frankfurt          13   0.959   0.919   0.939      0.974   1.000   1.000
New York           13   0.959   0.898   0.927      0.923   1.000   1.000
San Francisco      10   0.980   0.851   0.911      1.000   1.000   0.933
all of them        74   0.945   0.918   0.931      0.950   1.000   0.991
```
