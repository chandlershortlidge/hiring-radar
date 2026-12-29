# Eval 20261228T203611Z_dev_x2-8103a85079

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-8103a85079`, taxonomy v21, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.927 | 0.926 | 0.928 |
| recall | 0.944 | 0.937 | 0.952 |
| f1 | 0.935 | 0.933 | 0.939 |
| requirement_accuracy | 0.936 | 0.926 | 0.942 |
| seniority_accuracy | 0.932 | 0.897 | 0.949 |
| german_accuracy | 0.996 | 0.987 | 1.000 |
| degree_accuracy | 0.969 | 0.960 | 0.973 |
| production_accuracy | 0.847 | 0.833 | 0.875 |
| production_signal_agreement | 0.826 | 0.778 | 0.900 |
| grounding_accuracy | 0.997 | 0.994 | 0.998 |
| group_f1 | 0.846 | 0.796 | 0.885 |
| rank_spearman | 0.961 | 0.957 | 0.968 |
| top10_overlap | 0.967 | 0.900 | 1.000 |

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
| 4 | software-engineering | evaluation |
| 5 | evaluation | rag |
| 6 | rag | software-engineering |
| 7 | cloud | machine-learning |
| 8 | machine-learning | cloud |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- ai-deployment: 22
- software-engineering: 21
- agents: 11
- cloud: 9
- cybersecurity: 7
- backend-development: 6
- data-privacy-and-security: 5
- mlops: 5
- hallucination-detection: 5
- frontend-development: 4
- llms: 4
- model-development: 4
- prompt-engineering: 3
- testing: 3
- ai-ml: 3

## Most-frequent extras (all runs)

- ai-ml: 36
- apis: 27
- testing: 13
- software-engineering: 11
- ai-deployment: 10
- observability: 9
- data-engineering: 9
- ai-governance: 8
- machine-learning: 7
- data-privacy-and-security: 7
- tool-calling: 7
- context-engineering: 6
- ai-developer-tooling: 6
- data-science: 5
- software-architecture: 5

## Proposed new skills (all runs)

- Triton: 5
- Hex: 5
- Claude: 5
- Design Patterns: 5
- Agile Methods: 4
- Dataflow: 4
- Google Cloud Pub/Sub: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.918   0.967   0.942      0.877   0.986   1.000
Berlin             15   0.922   0.932   0.927      0.956   1.000   1.000
Frankfurt          13   0.938   0.922   0.930      0.923   1.000   0.974
New York           13   0.918   0.957   0.937      1.000   1.000   0.923
San Francisco      10   0.969   0.904   0.936      0.967   1.000   0.900
all of them        78   0.927   0.944   0.935      0.932   0.996   0.969
```
