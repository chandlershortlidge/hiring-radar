# Eval 20261229T105227Z_heldout_x2-029b652215

- split: `heldout`, goldens: 60, repeats: 3
- model: `claude-haiku-5-5`, extractor: `x2-029b652215`, taxonomy v24, output cap 8192

| metric | mean | min | max |
|---|---|---|---|
| precision | 0.922 | 0.921 | 0.922 |
| recall | 0.911 | 0.907 | 0.914 |
| f1 | 0.916 | 0.915 | 0.917 |
| requirement_accuracy | 0.981 | 0.978 | 0.987 |
| seniority_accuracy | 0.878 | 0.867 | 0.883 |
| german_accuracy | 0.989 | 0.983 | 1.000 |
| degree_accuracy | 0.917 | 0.917 | 0.917 |
| production_accuracy | 0.833 | 0.750 | 1.000 |
| production_signal_agreement | 1.000 | 1.000 | 1.000 |
| grounding_accuracy | 0.994 | 0.988 | 0.998 |
| group_f1 | 0.835 | 0.831 | 0.844 |
| rank_spearman | 0.896 | 0.893 | 0.902 |
| top10_overlap | 0.767 | 0.700 | 0.800 |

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
| 4 | kubernetes | agents |
| 5 | agents | kubernetes |
| 6 | rag | rag |
| 7 | software-engineering | ci-cd |
| 8 | ci-cd | machine-learning |
| 9 | ai-deployment | azure |
| 10 | apis | aws |

## Most-missed skills (all runs)

- ai-deployment: 25
- software-engineering: 20
- cybersecurity: 17
- cloud: 12
- backend-development: 11
- apis: 10
- software-architecture: 9
- llms: 8
- data-privacy-and-security: 6
- full-stack-development: 6
- testing: 6
- observability: 6
- agents: 5
- model-serving: 4
- vector-databases: 4

## Most-frequent extras (all runs)

- ai-ml: 24
- context-engineering: 9
- access-control: 9
- multimodal-models: 9
- machine-learning: 6
- aws-lambda: 6
- vision-language-models: 6
- structured-data-extraction: 6
- amazon-eks: 6
- apis: 5
- inference-optimization: 5
- model-development: 4
- workflow-automation: 4
- ai-governance: 4
- polars: 3

## Proposed new skills (all runs)

- SAP: 6
- OpenAPI: 6
- Low-Code/No-Code Platforms: 4
- Object Detection: 4
- Object Tracking: 4
- Survival Analysis: 3
- Stream Processing: 3
- Appium: 3
- Cypress: 3
- Robot Framework: 3
- Selenium: 3
- SAP BTP: 3
- SAP Business AI: 3
- SAP Joule: 3
- Amazon CloudWatch: 3

## By city

Keys = answer keys behind each line; a city on a handful of keys is an indication, not a score.

```
city             keys    prec  recall      f1  seniority  german  degree
Berlin             21   0.915   0.921   0.918      0.873   1.000   0.905
Munich             15   0.930   0.936   0.933      1.000   1.000   1.000
Hamburg            14   0.917   0.849   0.882      0.714   0.952   0.857
San Francisco       5   0.910   0.846   0.877      1.000   1.000   1.000
not recorded        4   0.902   0.965   0.932      0.833   1.000   0.750
Remote (EU)         1   1.000   0.944   0.971      1.000   1.000   1.000
all of them        60   0.922   0.911   0.916      0.878   0.989   0.917
```
