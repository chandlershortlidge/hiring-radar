# Eval 20261229T182143Z_heldout_x2-17f8a6bbf0

- split: `heldout`, goldens: 60, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-17f8a6bbf0`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.933 | 0.933 | 0.934 |
| recall | 0.924 | 0.919 | 0.928 |
| f1 | 0.929 | 0.926 | 0.931 |
| requirement_accuracy | 0.980 | 0.974 | 0.986 |
| seniority_accuracy | 0.850 | 0.833 | 0.867 |
| german_accuracy | 0.989 | 0.983 | 1.000 |
| degree_accuracy | 0.911 | 0.900 | 0.933 |
| production_accuracy | 0.750 | 0.750 | 0.750 |
| production_signal_agreement | — | — | — |
| grounding_accuracy | 0.996 | 0.994 | 0.998 |
| group_f1 | 0.833 | 0.824 | 0.837 |
| rank_spearman | 0.897 | 0.886 | 0.902 |
| top10_overlap | 0.900 | 0.900 | 0.900 |

## Production experience, run 1

| class | support | precision | recall |
|---|---|---|---|
| required | 0 | — | — |
| nice_to_have | 1 | — | 0.000 |
| none | 3 | 0.750 | 1.000 |

Confusion (rows = gold, cols = predicted):

| gold \ pred | required | nice_to_have | none |
|---|---|---|---|
| required | 0 | 0 | 0 |
| nice_to_have | 0 | 0 | 1 |
| none | 0 | 0 | 3 |

Signal agreement where the class was right: — over 0 Goldens.

Errors in run 1: 0

## Top 10 skills, run 1

| # | gold | predicted |
|---|---|---|
| 1 | python | python |
| 2 | llms | llms |
| 3 | cloud | cloud |
| 4 | kubernetes | software-engineering |
| 5 | agents | ai-deployment |
| 6 | rag | kubernetes |
| 7 | software-engineering | rag |
| 8 | ci-cd | ci-cd |
| 9 | ai-deployment | agents |
| 10 | apis | azure |

## Most-missed skills (all runs)

- apis: 17
- cybersecurity: 14
- cloud: 12
- agents: 10
- software-architecture: 9
- backend-development: 8
- ai-deployment: 7
- data-privacy-and-security: 7
- distributed-systems: 6
- observability: 5
- llms: 5
- model-serving: 5
- full-stack-development: 5
- model-development: 5
- devops: 4

## Most-frequent extras (all runs)

- ai-deployment: 11
- context-engineering: 9
- access-control: 9
- multimodal-models: 9
- aws-lambda: 6
- vision-language-models: 6
- inference-optimization: 6
- structured-data-extraction: 6
- amazon-eks: 6
- ai-ml: 5
- azure-openai: 4
- polars: 3
- scipy: 3
- relational-databases: 3
- mlops: 3

## Proposed new skills (all runs)

- Low-Code/No-Code Platforms: 6
- OpenAPI: 5
- SAP: 4
- Survival Analysis: 3
- Distributed Data Processing: 3
- Appium: 3
- Cypress: 3
- Robot Framework: 3
- Selenium: 3
- SAP Business AI: 3
- SAP Joule: 3
- AWS AgentCore: 3
- Cohere: 3
- Railway: 3
- Supabase: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
Berlin             21   0.928   0.942   0.935      0.841   1.000   0.905
Munich             15   0.938   0.945   0.941      0.978   0.978   0.978
Hamburg            14   0.936   0.873   0.903      0.714   0.976   0.857
San Francisco       5   0.922   0.833   0.875      1.000   1.000   1.000
not recorded        4   0.909   0.936   0.922      0.667   1.000   0.750
Remote (EU)         1   1.000   0.989   0.994      1.000   1.000   1.000
all of them        60   0.933   0.924   0.929      0.850   0.989   0.911
```
