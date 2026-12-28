# Eval 20261228T053506Z_dev_x2-191de13374

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-191de13374`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.942 | 0.941 | 0.942 |
| recall | 0.930 | 0.928 | 0.932 |
| f1 | 0.936 | 0.935 | 0.937 |
| requirement_accuracy | 0.955 | 0.953 | 0.957 |
| seniority_accuracy | 0.950 | 0.932 | 0.959 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.972 | 0.972 | 0.972 |
| production_accuracy | 0.883 | 0.800 | 0.950 |
| production_signal_agreement | 0.852 | 0.778 | 0.889 |
| grounding_accuracy | 0.997 | 0.997 | 0.997 |
| group_f1 | 0.831 | 0.822 | 0.846 |
| rank_spearman | 0.965 | 0.964 | 0.968 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 8 | 0.667 | 1.000 |
| nice_to_have | 1 | 1.000 | 1.000 |
| none | 11 | 1.000 | 0.636 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 8 | 0 | 0 |
| nice_to_have | 0 | 1 | 0 |
| none | 4 | 0 | 7 |

Signal agreement where the class was right: 0.778 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | cloud |
| 6 | rag | evaluation |
| 7 | cloud | software-engineering |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | ci-cd | machine-learning |

## Most-missed skills (all runs)

- ai-deployment: 41
- software-engineering: 31
- agents: 11
- model-development: 11
- ai-ml: 6
- backend-development: 6
- cloud: 6
- cybersecurity: 6
- data-engineering: 6
- machine-learning: 5
- frontend-development: 5
- evaluation: 5
- mlops: 5
- data-privacy-and-security: 4
- explainable-ai: 4

## Most-frequent extras (all runs)

- apis: 28
- ai-ml: 18
- testing: 13
- observability: 9
- ai-deployment: 8
- software-engineering: 7
- access-control: 6
- data-privacy-and-security: 6
- tool-calling: 6
- data-engineering: 6
- context-engineering: 6
- data-pipelines: 5
- ci-cd: 4
- mlops: 4
- inference-optimization: 4

## Proposed new skills (all runs)

- Looker: 6
- Triton: 5
- Dataflow: 5
- Pub/Sub: 5
- SAFe: 4
- Scrum: 4
- Clustering: 4
- AWS Lambda: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Information Retrieval: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.929   0.967   0.948      0.971   1.000   1.000
Berlin             15   0.944   0.909   0.926      0.978   1.000   1.000
Frankfurt          13   0.947   0.910   0.928      0.923   1.000   1.000
New York           13   0.948   0.957   0.952      0.897   1.000   0.923
San Francisco      10   0.973   0.848   0.906      0.967   1.000   0.900
all of them        74   0.942   0.930   0.936      0.950   1.000   0.972
```
