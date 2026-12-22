## Summary
<2–3 câu: PR này làm gì, vì sao cần>

## Changes
- **Ingestion:** <download_data.py, load_raw.py, reconcile_row_counts.py: mỗi file 1 dòng>
- **dbt:** <_sources.yml, packages.yml>
- **Docs:** <data_profiling.md, data_model.md, README>

## How to test
```bash
<các lệnh reviewer chạy lại, giống README>
```

## Results
- Row-count reconciliation: <9/9 tables match>
- Source tests:
```text
<dán dòng tổng kết dbt test>
```
- Known warning: `unique` on `review_id` (expected, see data_profiling.md, issue 9)

## Checklist
- [ ] No credentials, project ID or local paths committed
- [ ] `dbt test --select "source:olist"`: 0 errors
- [ ] All links in docs checked on GitHub