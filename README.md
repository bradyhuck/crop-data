# crop-data

Public repository. Holds public USDA NASS Crop Progress data (national, weekly) for the Crop Progress page on empoweragtrading.com.
No keys or client content live here. The NASS API key is a GitHub Actions secret named `NASS_API_KEY`.

- `crop_data/build_crop_data.py` reads USDA NASS Quick Stats and writes `data/crop/crop_weekly.json` and `data/crop/crop_status.json`.
- `.github/workflows/crop-data.yml` runs it after the Monday release.
