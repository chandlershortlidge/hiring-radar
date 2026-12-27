# Eval 20261227T133855Z_dev_x2-a251c069c9

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-a251c069c9`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.941 | 0.938 | 0.946 |
| recall | 0.923 | 0.922 | 0.926 |
| f1 | 0.932 | 0.930 | 0.933 |
| requirement_accuracy | 0.949 | 0.947 | 0.951 |
| seniority_accuracy | 0.937 | 0.932 | 0.946 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.981 | 0.972 | 0.986 |
| production_accuracy | 0.883 | 0.800 | 0.950 |
| production_signal_agreement | 0.784 | 0.714 | 0.889 |
| grounding_accuracy | 0.999 | 0.997 | 0.999 |
| group_f1 | 0.872 | 0.861 | 0.882 |
| rank_spearman | 0.964 | 0.958 | 0.968 |
| top10_overlap | 0.867 | 0.800 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.778 | 0.875 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.818 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 7 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 0.714 over 7 Goldens.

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
| 7 | cloud | ci-cd |
| 8 | machine-learning | aws |
| 9 | aws | machine-learning |
| 10 | apis | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 41
- software-engineering: 37
- apis: 13
- agents: 10
- ai-ml: 7
- model-development: 7
- cybersecurity: 7
- data-privacy-and-security: 6
- backend-development: 6
- frontend-development: 6
- cloud: 6
- testing: 5
- ai-infrastructure: 5
- data-engineering: 5
- machine-learning: 4

## Most-frequent extras (all runs)

- ai-ml: 20
- testing: 16
- observability: 12
- data-engineering: 10
- ai-deployment: 7
- access-control: 6
- data-pipelines: 6
- data-privacy-and-security: 6
- tool-calling: 6
- context-engineering: 6
- software-architecture: 5
- software-engineering: 5
- chain-of-thought: 4
- workflow-automation: 4
- jupyter-notebooks: 3

## Proposed new skills (all runs)

- Looker: 7
- Dataflow: 6
- Pub/Sub: 6
- Triton: 5
- JSON: 5
- Design Patterns: 5
- Information Retrieval: 4
- Hex: 4
- AWS ECS: 3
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
not recorded       23   0.936   0.959   0.947      0.928   1.000   1.000
Berlin             15   0.927   0.918   0.923      1.000   1.000   1.000
Frankfurt          13   0.939   0.919   0.929      0.872   1.000   1.000
New York           13   0.958   0.920   0.939      0.923   1.000   0.974
San Francisco      10   0.979   0.817   0.891      0.967   1.000   0.900
all of them        74   0.941   0.923   0.932      0.937   1.000   0.981
```
