# Eval 20261228T194622Z_dev_x2-8103a85079

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-8103a85079`, taxonomy v21, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.930 | 0.925 | 0.932 |
| recall | 0.938 | 0.925 | 0.945 |
| f1 | 0.934 | 0.925 | 0.939 |
| requirement_accuracy | 0.935 | 0.934 | 0.936 |
| seniority_accuracy | 0.936 | 0.897 | 0.962 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.973 | 0.973 | 0.973 |
| production_accuracy | 0.903 | 0.875 | 0.917 |
| production_signal_agreement | 0.900 | 0.800 | 1.000 |
| grounding_accuracy | 0.998 | 0.997 | 0.999 |
| group_f1 | 0.838 | 0.812 | 0.867 |
| rank_spearman | 0.956 | 0.950 | 0.961 |
| top10_overlap | 1.000 | 1.000 | 1.000 |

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

Signal agreement where the class was right: 1.000 over 10 Goldens.

Errors in run 1: 2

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
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 28
- ai-deployment: 19
- agents: 9
- cloud: 8
- backend-development: 6
- frontend-development: 6
- model-development: 6
- cybersecurity: 6
- data-privacy-and-security: 5
- data-engineering: 5
- prompt-engineering: 4
- testing: 4
- ml-engineering: 4
- agent-state-management: 4
- llms: 4

## Most-frequent extras (all runs)

- ai-ml: 30
- apis: 28
- testing: 14
- software-engineering: 9
- machine-learning: 8
- ai-governance: 8
- observability: 8
- ai-deployment: 8
- tool-calling: 8
- data-engineering: 8
- access-control: 6
- data-privacy-and-security: 6
- context-engineering: 6
- ai-developer-tooling: 6
- data-pipelines: 5

## Proposed new skills (all runs)

- Hex: 5
- Claude: 5
- Design Patterns: 5
- Triton: 4
- Voicebots: 4
- Dataflow: 4
- Data Mining: 3
- ASIC: 3
- CUDA Graphs: 3
- CuTe DSL: 3
- FPGA: 3
- Pallas: 3
- XLA: 3
- Fivetran: 3
- Hightouch: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.921   0.978   0.949      0.938   1.000   1.000
Berlin             15   0.920   0.908   0.914      0.956   1.000   1.000
Frankfurt          13   0.944   0.916   0.930      0.923   1.000   1.000
New York           13   0.924   0.937   0.931      0.897   1.000   0.923
San Francisco      10   0.975   0.887   0.929      0.967   1.000   0.900
all of them        78   0.930   0.938   0.934      0.936   1.000   0.973
```
