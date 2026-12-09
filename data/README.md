# Data Directory

| Folder | What goes here | In Git? |
|---|---|---|
| `raw/` | IBM HR Analytics Attrition dataset (`WA_Fn-UseC_-HR-Employee-Attrition.csv`, 1,470 rows). Never edit this file. | Yes |
| `interim/` | Scratch outputs while experimenting | No |
| `processed/` | CSVs produced by `scripts/generate_dataset.py`, ready to load into the staging schema | No |

Source: [IBM HR Analytics Employee Attrition & Performance (Kaggle)](https://www.kaggle.com/datasets/pavansubhasht/ibm-hr-analytics-attrition-dataset)

The generated files are large (100k+ rows each), so they are rebuilt locally
instead of being committed. The generator uses a fixed seed, so everyone on the
team gets the same output.
