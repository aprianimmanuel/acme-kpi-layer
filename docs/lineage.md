# Lineage graph

The dbt docs site draws the lineage of every model. The graph that matters most here is the one around `metric_registry`: the staged and KPI-base models feed `dim_customer` and `metric_registry`, and the four `rpt_*` reports read only the registry. That is the picture behind "two dashboards, one number".

## Serve the docs locally

```bash
make build        # once, so the catalog has the tables (make docs builds if the database is missing)
make docs         # dbt docs generate, writes target/
make docs-serve   # serves target/ on http://127.0.0.1:8080 (DOCS_PORT=9000 make docs-serve to change the port)
```

The server is bound to `127.0.0.1`: other machines cannot reach it. Stop it with Ctrl+C.

## Capture the screenshot

1. Open `http://127.0.0.1:8080` in a browser.
2. In the left tree, open `acme_kpi_layer` > `models` > `gold` and select `metric_registry`.
3. Click the **Lineage graph** button (bottom right of the page).
4. To show only the neighbourhood of the registry, type `+metric_registry+` in the selector box under "Select", or leave it as is for the whole graph. Hide the `tests` and `seeds` nodes with the exclude box if the graph is crowded.
5. Take the screenshot of the graph area only, not the whole browser window.

## Before sharing a screenshot

- Take it **only from the local synthetic build**: the docs generated from the synthetic dataset on your own machine. Never from a build against any other warehouse.
- Check it for local paths and names before it leaves the machine: the browser address bar, the window title, a node's detail panel (the "Details" tab shows the file path and, for sources, the parquet location) and your account name in the browser chrome. Crop, or do not open those panels.
- Never publish `target/` or `logs/`, nor a zip of them. `target/` holds `manifest.json` and `catalog.json` with absolute local paths. Publish a screenshot, not the docs site.
- Run `make scan` first if the image or its caption was written in the repo. It checks text files only, so it does not read the image: look at the picture itself.
