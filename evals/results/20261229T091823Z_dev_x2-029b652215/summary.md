# Eval 20261229T091823Z_dev_x2-029b652215

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-029b652215`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.929 | 0.924 | 0.932 |
| recall | 0.943 | 0.939 | 0.947 |
| f1 | 0.936 | 0.934 | 0.937 |
| requirement_accuracy | 0.941 | 0.939 | 0.942 |
| seniority_accuracy | 0.953 | 0.923 | 0.987 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 1.000 | 1.000 | 1.000 |
| production_accuracy | 0.889 | 0.875 | 0.917 |
| production_signal_agreement | 0.833 | 0.600 | 1.000 |
| grounding_accuracy | 0.997 | 0.996 | 0.998 |
| group_f1 | 0.870 | 0.838 | 0.914 |
| rank_spearman | 0.955 | 0.949 | 0.959 |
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

- software-engineering: 29
- ai-deployment: 19
- agents: 10
- model-development: 6
- machine-learning: 6
- backend-development: 6
- frontend-development: 6
- cloud: 6
- mlops: 5
- software-architecture: 5
- cybersecurity: 5
- data-engineering: 5
- testing: 4
- networking: 4
- ai-ml: 4

## Most-frequent extras (all runs)

- ai-ml: 32
- apis: 28
- testing: 13
- software-engineering: 10
- observability: 9
- data-pipelines: 9
- machine-learning: 7
- data-privacy-and-security: 7
- ai-deployment: 7
- software-architecture: 7
- data-engineering: 7
- access-control: 6
- tool-calling: 6
- context-engineering: 6
- ai-developer-tooling: 6

## Proposed new skills (all runs)

- Triton: 6
- Hex: 5
- Agile Methods: 5
- Claude: 4
- JSON: 4
- Design Patterns: 4
- SAFe: 4
- Scrum: 4
- Data Mining: 3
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
not recorded       27   0.916   0.979   0.946      0.951   1.000   1.000
Berlin             15   0.929   0.928   0.928      1.000   1.000   1.000
Frankfurt          13   0.937   0.910   0.924      0.846   1.000   1.000
New York           13   0.928   0.944   0.936      1.000   1.000   1.000
San Francisco      10   0.972   0.883   0.925      0.967   1.000   1.000
all of them        78   0.929   0.943   0.936      0.953   1.000   1.000
```
