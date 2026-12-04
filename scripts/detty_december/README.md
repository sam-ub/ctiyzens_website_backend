# Detty December data preparation

`prepare.py` turns the programme's source files into the compact files the API
serves from `app/modules/detty_december/data/`, and the map images the website
serves from `public/detty-december/`. It is **not** part of the build or the
deploy: the data is a one-off snapshot, so the outputs are committed.

Run it again only if corrected source files arrive:

```bash
pip install rasterio shapely pillow numpy
python scripts/detty_december/prepare.py \
    --source "/path/to/Detty December" \
    --lgas /path/to/geoBoundaries-NGA-ADM2.geojson \
    --frontend ../cityzens-website/public/detty-december
```

- **Source:** the `Detty December.zip` in the programme's Google Drive, unpacked.
- **LGA boundaries:** geoBoundaries gbOpen, Nigeria ADM2 (CC BY 4.0):
  `https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/main/releaseData/gbOpen/NGA/ADM2/geoBoundaries-NGA-ADM2.geojson`

The script prints a table comparing the stored grids with the min / mean / max
recorded in each GeoTIFF's `.aux.xml`, and stops if any differs by more than
0.01 °C. The land surface temperature stays on its original 30 m grid
(EPSG:26331); only the website's colour images are reprojected, for display.
