## 2027-01-02 — License aggregated skill-demand statistics under CC BY 4.0 (HIR-1370)

After Google Search Console reported a non-critical `Missing field "license"` warning on the `Dataset` JSON-LD for `/about-the-data` (also emitted on `/<city>/market` pages), Chandler approved in chat licensing Hiring Radar's aggregated skill-demand statistics under Creative Commons Attribution 4.0 (`https://creativecommons.org/licenses/by/4.0/`).

- **Scope:** Only Hiring Radar's aggregated skill-demand statistics are licensed under `CC BY 4.0`, allowing citation and reuse with attribution back to Hiring Radar. Original job postings remain the property of their employers. The repository code remains MIT-licensed (`LICENSE`).
- **Why not `CC BY-NC 4.0`:** Non-commercial restrictions discourage newsletters, trade press, and ad-supported blogs from citing the dataset and linking back.
- **Where published:** Emitted as `"license": "https://creativecommons.org/licenses/by/4.0/"` in `dataset_jsonld()` (`app/seo_schema.py`) and stated plainly on `/about-the-data` (`web/src/AboutData.jsx` and `render_about()` in `app/seo_render.py`).
