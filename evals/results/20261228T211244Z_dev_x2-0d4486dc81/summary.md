# Eval 20261228T211244Z_dev_x2-0d4486dc81

- split: `dev`, goldens: 78, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-0d4486dc81`, taxonomy v20, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.930 | 0.927 | 0.933 |
| recall | 0.941 | 0.939 | 0.943 |
| f1 | 0.935 | 0.934 | 0.936 |
| requirement_accuracy | 0.940 | 0.936 | 0.945 |
| seniority_accuracy | 0.962 | 0.949 | 0.974 |
| german_accuracy | 1.000 | 1.000 | 1.000 |
| degree_accuracy | 0.973 | 0.973 | 0.973 |
| production_accuracy | 0.875 | 0.875 | 0.875 |
| production_signal_agreement | 0.785 | 0.778 | 0.800 |
| grounding_accuracy | 0.996 | 0.993 | 0.998 |
| group_f1 | 0.843 | 0.821 | 0.869 |
| rank_spearman | 0.959 | 0.958 | 0.962 |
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

Signal agreement where the class was right: 0.800 over 10 Goldens.

Errors in run 1: 1

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | agents | agents |
| 4 | software-engineering | rag |
| 5 | evaluation | evaluation |
| 6 | rag | cloud |
| 7 | cloud | machine-learning |
| 8 | machine-learning | software-engineering |
| 9 | aws | aws |
| 10 | ci-cd | ci-cd |

## Most-missed skills (all runs)

- software-engineering: 27
- ai-deployment: 24
- agents: 10
- llms: 6
- frontend-development: 6
- evaluation: 6
- model-development: 6
- backend-development: 5
- mlops: 5
- cybersecurity: 5
- hallucination-detection: 5
- data-engineering: 5
- ai-ml: 5
- data-privacy-and-security: 4
- software-architecture: 4

## Most-frequent extras (all runs)

- ai-ml: 29
- apis: 26
- testing: 12
- data-privacy-and-security: 9
- observability: 9
- ai-deployment: 9
- data-engineering: 8
- ai-governance: 7
- tool-calling: 7
- machine-learning: 7
- access-control: 6
- software-architecture: 6
- context-engineering: 6
- software-engineering: 6
- ai-developer-tooling: 6

## Proposed new skills (all runs)

- Looker: 9
- Hex: 6
- Google Pub/Sub: 6
- Triton: 5
- Claude: 5
- SAFe: 4
- Scrum: 4
- Clustering: 4
- Dataflow: 4
- Design Patterns: 4
- Agent-to-Agent (A2A) communication: 3
- Amazon ECS: 3
- AWS Lambda: 3
- Custom chaining frameworks: 3
- Data Mining: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
not recorded       27   0.920   0.967   0.943      0.975   1.000   1.000
Berlin             15   0.924   0.926   0.925      1.000   1.000   1.000
Frankfurt          13   0.936   0.924   0.930      0.846   1.000   1.000
New York           13   0.931   0.942   0.937      1.000   1.000   0.923
San Francisco      10   0.975   0.895   0.933      0.967   1.000   0.900
all of them        78   0.930   0.941   0.935      0.962   1.000   0.973
```
