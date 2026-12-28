# Eval 20261228T043902Z_dev_x2-a0f418dab3

- split: `dev`, goldens: 74, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-a0f418dab3`, taxonomy v15, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.940 | 0.935 | 0.944 |
| recall | 0.931 | 0.929 | 0.933 |
| f1 | 0.936 | 0.934 | 0.938 |
| requirement_accuracy | 0.954 | 0.950 | 0.958 |
| seniority_accuracy | 0.946 | 0.932 | 0.959 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.977 | 0.972 | 0.986 |
| production_accuracy | 0.850 | 0.750 | 0.950 |
| production_signal_agreement | 0.915 | 0.857 | 1.000 |
| grounding_accuracy | 0.998 | 0.995 | 1.000 |
| group_f1 | 0.861 | 0.834 | 0.877 |
| rank_spearman | 0.968 | 0.965 | 0.975 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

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
| 4 | software-engineering | evaluation |
| 5 | evaluation | rag |
| 6 | rag | cloud |
| 7 | cloud | software-engineering |
| 8 | machine-learning | aws |
| 9 | aws | ci-cd |
| 10 | ci-cd | machine-learning |

## Most-missed skills (all runs)

- ai-deployment: 39
- software-engineering: 29
- agents: 11
- ai-ml: 7
- machine-learning: 7
- model-development: 7
- cybersecurity: 7
- frontend-development: 6
- cloud: 5
- software-architecture: 5
- backend-development: 5
- data-engineering: 5
- prompt-engineering: 4
- mlops: 4
- observability: 4

## Most-frequent extras (all runs)

- apis: 27
- ai-ml: 19
- testing: 14
- observability: 9
- ai-deployment: 9
- software-engineering: 8
- data-pipelines: 6
- data-privacy-and-security: 6
- tool-calling: 6
- data-engineering: 6
- context-engineering: 6
- access-control: 5
- software-architecture: 4
- jupyter-notebooks: 3
- aws-s3: 3

## Proposed new skills (all runs)

- Looker: 7
- Triton: 6
- Dataflow: 6
- Pub/Sub: 6
- JSON: 5
- Design Patterns: 5
- Hex: 4
- Voicebots: 4
- Webhooks: 4
- Agile Methods: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       23   0.926   0.966   0.945      0.942   1.000   1.000
Berlin             15   0.940   0.922   0.931      1.000   1.000   1.000
Frankfurt          13   0.953   0.924   0.938      0.897   1.000   1.000
New York           13   0.948   0.942   0.945      0.923   1.000   0.949
San Francisco      10   0.976   0.827   0.896      0.967   1.000   0.900
all of them        74   0.940   0.931   0.936      0.946   1.000   0.977
```
