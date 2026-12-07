# West Yorkshire geographies

Interactive maps comparing the geographies used by services across West Yorkshire: census areas, local government, health (NHS), police and safety, Bradford Council layers, Bradford family hub catchments, and service locations (GP practices and branch surgeries, hospitals, urgent care, pharmacies, NHS dentists, care homes, schools, family hub sites, police stations).

**View it:** <a href="https://francescapontin.github.io/west-yorkshire-geographies/" target="_blank">https://francescapontin.github.io/west-yorkshire-geographies/</a>

- `index.html`: the page (self-contained; open it in a browser).
- `index.qmd`: the Quarto source. Render with `quarto render index.qmd` (Python with pandas and plotly).
- `data/`: the simplified, West Yorkshire-filtered layers the page reads, plus `layers.csv` (sources, dates, links), `chains.csv` and `nesting.csv`.
- `scripts/`: how `data/` was made. `fetch_service_points.py` downloads service locations; `make_geography_layers.py` picks the latest boundary of each geography, simplifies it and works out nesting. They run in the source project, where the full boundary downloads live; set the `BOUNDARY_DIR` environment variable to that folder of West Yorkshire boundary files.

Sources: ONS Open Geography Portal, NHS England (ODS, ERIC), DfE Get Information About Schools, data.police.uk, Bradford Council open data, all under the Open Government Licence. Basemap © OpenStreetMap contributors. Bradford family hub catchments are calculated (approximate), not official boundaries.

> **Made with AI support:** this dashboard, and the cleaning and preparation of the underlying data, were done with the support of Claude (Anthropic's AI assistant). Check figures and boundaries against the original sources before relying on them.
