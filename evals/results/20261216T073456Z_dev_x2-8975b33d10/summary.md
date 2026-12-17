# Eval 20261216T073456Z_dev_x2-8975b33d10

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-8975b33d10`, taxonomy v14, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.935 | 0.932 | 0.937 |
| recall | 0.933 | 0.930 | 0.939 |
| f1 | 0.934 | 0.932 | 0.938 |
| requirement_accuracy | 0.951 | 0.948 | 0.955 |
| seniority_accuracy | 0.946 | 0.932 | 0.973 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.967 | 0.958 | 0.972 |
| production_accuracy | 0.900 | 0.800 | 0.950 |
| production_signal_agreement | 0.958 | 0.875 | 1.000 |
| grounding_accuracy | 0.997 | 0.996 | 0.998 |
| group_f1 | 0.861 | 0.810 | 0.893 |
| rank_spearman | 0.968 | 0.962 | 0.974 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.889 | 1.000 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 1.000 | 1.000 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 1 | 0 | 0 |
| none | 0 | 0 | 11 |

Signal agreement where the class was right: 0.875 over 8 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | software-engineering |
| 7 | cloud | cloud |
| 8 | machine-learning | machine-learning |
| 9 | aws | aws |
| 10 | apis | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 38
- software-engineering: 25
- agents: 11
- apis: 11
- ai-ml: 7
- backend-development: 6
- model-development: 6
- explainable-ai: 6
- machine-learning: 5
- data-privacy-and-security: 5
- software-architecture: 5
- cybersecurity: 5
- frontend-development: 4
- evaluation: 4
- observability: 4

## Most-frequent extras (all runs)

- ai-ml: 20
- software-engineering: 18
- testing: 15
- observability: 13
- data-engineering: 9
- data-privacy-and-security: 8
- data-pipelines: 6
- ai-deployment: 6
- tool-calling: 6
- context-engineering: 6
- access-control: 5
- cybersecurity: 5
- machine-learning: 5
- chain-of-thought: 4
- software-architecture: 4

## Proposed new skills (all runs)

- Looker: 8
- Triton: 6
- Dataflow: 6
- Pub/Sub: 6
- Hex: 5
- JSON: 5
- Voicebots: 5
- Agile methods: 5
- Design Patterns: 4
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
not recorded       23   0.926   0.967   0.946      0.913   1.000   1.000
Berlin             15   0.935   0.924   0.929      1.000   1.000   1.000
Frankfurt          13   0.935   0.921   0.928      0.974   1.000   1.000
New York           13   0.943   0.949   0.946      0.872   1.000   0.872
San Francisco      10   0.960   0.838   0.895      1.000   1.000   0.933
all of them        74   0.935   0.933   0.934      0.946   1.000   0.967
```
