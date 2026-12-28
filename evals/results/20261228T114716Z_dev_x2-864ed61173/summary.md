# Eval 20261228T114716Z_dev_x2-864ed61173

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-864ed61173`, taxonomy v18, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.929 | 0.924 | 0.934 |
| recall | 0.935 | 0.933 | 0.938 |
| f1 | 0.932 | 0.928 | 0.934 |
| requirement_accuracy | 0.958 | 0.955 | 0.960 |
| seniority_accuracy | 0.959 | 0.946 | 0.986 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.817 | 0.700 | 0.900 |
| production_signal_agreement | 0.843 | 0.750 | 1.000 |
| grounding_accuracy | 0.998 | 0.997 | 0.998 |
| group_f1 | 0.839 | 0.817 | 0.859 |
| rank_spearman | 0.958 | 0.954 | 0.963 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.800 | 1.000 |
| nice_to_have | 1 | — | 0.000 |
| none | 11 | 0.900 | 0.818 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 9 |

Signal agreement where the class was right: 0.750 over 8 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | evaluation |
| 5 | evaluation | rag |
| 6 | rag | cloud |
| 7 | cloud | machine-learning |
| 8 | machine-learning | software-engineering |
| 9 | aws | ci-cd |
| 10 | ci-cd | aws |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 29
- agents: 11
- model-development: 9
- ai-ml: 7
- cybersecurity: 7
- backend-development: 6
- data-engineering: 6
- frontend-development: 5
- cloud: 5
- machine-learning: 4
- data-privacy-and-security: 4
- ai-infrastructure: 4
- explainable-ai: 4
- hallucination-detection: 4

## Most-frequent extras (all runs)

- apis: 28
- ai-ml: 21
- testing: 15
- software-engineering: 13
- observability: 10
- data-engineering: 10
- ai-deployment: 8
- access-control: 6
- data-privacy-and-security: 6
- tool-calling: 6
- machine-learning: 6
- context-engineering: 6
- ci-cd: 5
- data-pipelines: 5
- ai-governance: 5

## Proposed new skills (all runs)

- Looker: 9
- Triton: 6
- Hex: 6
- Agile Methods: 5
- Dataflow: 5
- Pub/Sub: 5
- GitLab: 4
- Mistral: 4
- Ollama: 4
- AWS Lambda: 3
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.917   0.974   0.944      0.957   1.000   1.000
Berlin             15   0.926   0.921   0.923      0.978   1.000   1.000
Frankfurt          13   0.946   0.925   0.936      0.923   1.000   1.000
New York           13   0.931   0.942   0.937      1.000   1.000   0.923
San Francisco      10   0.960   0.836   0.894      0.933   1.000   0.900
all of them        74   0.929   0.935   0.932      0.959   1.000   0.972
```
