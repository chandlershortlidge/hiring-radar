# Eval 20261229T063804Z_dev_x2-435c989186

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-435c989186`, taxonomy v23, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.924 | 0.921 | 0.929 |
| recall | 0.937 | 0.929 | 0.944 |
| f1 | 0.930 | 0.929 | 0.932 |
| requirement_accuracy | 0.941 | 0.937 | 0.950 |
| seniority_accuracy | 0.949 | 0.936 | 0.962 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 1.000 | 1.000 | 1.000 |
| production_accuracy | 0.847 | 0.792 | 0.917 |
| production_signal_agreement | 0.865 | 0.778 | 1.000 |
| grounding_accuracy | 0.996 | 0.994 | 0.998 |
| group_f1 | 0.828 | 0.815 | 0.853 |
| rank_spearman | 0.956 | 0.951 | 0.960 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 10 | 0.818 | 0.900 |
| nice_to_have | 1 | — | 0.000 |
| none | 13 | 0.846 | 0.846 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 9 | 0 | 1 |
| nice_to_have | 0 | 0 | 1 |
| none | 2 | 0 | 11 |

Signal agreement where the class was right: 0.778 over 9 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | machine-learning |
| 7 | cloud | cloud |
| 8 | machine-learning | software-engineering |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 22
- ai-deployment: 22
- agents: 10
- machine-learning: 7
- cloud: 7
- observability: 6
- data-privacy-and-security: 6
- backend-development: 6
- mlops: 6
- testing: 5
- software-architecture: 5
- cybersecurity: 5
- frontend-development: 4
- prompt-engineering: 3
- ml-engineering: 3

## Most-frequent extras (all runs)

- ai-ml: 34
- apis: 28
- testing: 14
- observability: 10
- ai-deployment: 9
- software-engineering: 8
- tool-calling: 8
- data-engineering: 8
- data-privacy-and-security: 7
- data-pipelines: 7
- machine-learning: 6
- context-engineering: 6
- ai-developer-tooling: 6
- access-control: 5
- ai-governance: 5

## Proposed new skills (all runs)

- Triton: 5
- Hex: 5
- Claude: 5
- Agile Methods: 4
- Design Patterns: 4
- Mistral: 4
- Data Mining: 3
- ASIC: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3
- Hightouch: 3
- Omni: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.910   0.974   0.941      0.926   1.000   1.000
Berlin             15   0.919   0.900   0.909      0.978   1.000   1.000
Frankfurt          13   0.936   0.914   0.925      0.923   1.000   1.000
New York           13   0.924   0.932   0.928      0.949   1.000   1.000
San Francisco      10   0.976   0.912   0.943      1.000   1.000   1.000
all of them        78   0.924   0.937   0.930      0.949   1.000   1.000
```
