# Eval 20261224T203417Z_dev_x2-81cbbd68ad

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-81cbbd68ad`, taxonomy v14, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.947 | 0.940 | 0.952 |
| recall | 0.933 | 0.929 | 0.935 |
| f1 | 0.940 | 0.934 | 0.943 |
| requirement_accuracy | 0.951 | 0.947 | 0.952 |
| seniority_accuracy | 0.946 | 0.919 | 0.959 |
| german_accuracy | 0.995 | 0.986 | 1.000 |
| degree_accuracy | 0.981 | 0.972 | 0.986 |
| production_accuracy | 0.883 | 0.850 | 0.950 |
| production_signal_agreement | 0.963 | 0.889 | 1.000 |
| grounding_accuracy | 0.996 | 0.994 | 0.998 |
| group_f1 | 0.877 | 0.835 | 0.942 |
| rank_spearman | 0.973 | 0.965 | 0.980 |
| top10_overlap | 0.867 | 0.800 | 0.900 |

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

Signal agreement where the class was right: 1.000 over 7 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | evaluation |
| 5 | evaluation | cloud |
| 6 | rag | rag |
| 7 | cloud | machine-learning |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | apis | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 38
- software-engineering: 31
- apis: 12
- agents: 11
- ai-ml: 9
- backend-development: 6
- frontend-development: 6
- model-development: 6
- cybersecurity: 6
- machine-learning: 5
- llms: 5
- prompt-engineering: 4
- ml-engineering: 4
- cloud: 4
- networking: 3

## Most-frequent extras (all runs)

- ai-ml: 17
- testing: 15
- observability: 12
- ai-deployment: 8
- data-pipelines: 7
- machine-learning: 6
- software-engineering: 6
- tool-calling: 6
- data-engineering: 6
- context-engineering: 6
- data-privacy-and-security: 5
- access-control: 5
- cloud: 4
- jupyter-notebooks: 3
- chain-of-thought: 3

## Proposed new skills (all runs)

- Looker: 9
- Hex: 6
- Dataflow: 6
- Pub/Sub: 6
- Triton: 5
- Clustering: 4
- JSON: 4
- Design Patterns: 4
- Scrum: 4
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
not recorded       23   0.937   0.965   0.951      0.928   1.000   1.000
Berlin             15   0.941   0.924   0.932      1.000   0.978   1.000
Frankfurt          13   0.940   0.933   0.936      0.897   1.000   1.000
New York           13   0.971   0.943   0.957      0.923   1.000   0.974
San Francisco      10   0.986   0.826   0.899      1.000   1.000   0.900
all of them        74   0.947   0.933   0.940      0.946   0.995   0.981
```
