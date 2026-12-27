# Eval 20261227T173001Z_dev_x2-c6bf156c03

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-c6bf156c03`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.945 | 0.941 | 0.951 |
| recall | 0.923 | 0.921 | 0.926 |
| f1 | 0.934 | 0.931 | 0.938 |
| requirement_accuracy | 0.951 | 0.947 | 0.953 |
| seniority_accuracy | 0.932 | 0.919 | 0.946 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.900 | 0.850 | 0.950 |
| production_signal_agreement | 0.884 | 0.875 | 0.889 |
| grounding_accuracy | 0.995 | 0.992 | 0.996 |
| group_f1 | 0.849 | 0.797 | 0.884 |
| rank_spearman | 0.965 | 0.958 | 0.970 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.889 | 1.000 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 1.000 | 0.909 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 1 | 0 |
| none | 1 | 0 | 10 |

Signal agreement where the class was right: 0.889 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | cloud |
| 5 | evaluation | evaluation |
| 6 | rag | rag |
| 7 | cloud | aws |
| 8 | machine-learning | ci-cd |
| 9 | aws | machine-learning |
| 10 | apis | software-engineering |

## Most-missed skills (all runs)

- ai-deployment: 44
- software-engineering: 30
- apis: 12
- agents: 10
- ai-ml: 9
- cloud: 7
- cybersecurity: 7
- backend-development: 6
- model-development: 6
- data-engineering: 6
- evaluation: 5
- machine-learning: 5
- frontend-development: 5
- mlops: 5
- explainable-ai: 5

## Most-frequent extras (all runs)

- ai-ml: 18
- testing: 15
- data-pipelines: 10
- observability: 10
- ai-deployment: 7
- data-engineering: 7
- data-privacy-and-security: 6
- tool-calling: 6
- context-engineering: 6
- access-control: 5
- machine-learning: 5
- software-architecture: 4
- cloud: 4
- mlops: 4
- software-engineering: 4

## Proposed new skills (all runs)

- Looker: 8
- Voicebots: 6
- Design Patterns: 6
- Triton: 5
- Hex: 5
- Agile Methods: 5
- Dataflow: 5
- Pub/Sub: 5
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
not recorded       23   0.934   0.962   0.947      0.957   1.000   1.000
Berlin             15   0.943   0.914   0.929      1.000   1.000   1.000
Frankfurt          13   0.944   0.907   0.925      0.846   1.000   1.000
New York           13   0.970   0.934   0.952      0.872   1.000   0.923
San Francisco      10   0.976   0.820   0.891      0.967   1.000   0.900
all of them        74   0.945   0.923   0.934      0.932   1.000   0.972
```
