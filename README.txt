AirSense Pro — Professional Edition
===================================

START ON WINDOWS
1. Extract the entire ZIP into a folder.
2. Open AirSense_Python and double-click run_airsense.bat, or open a terminal
   in that folder and run: py -3.13 app.py
   Python 3.12 is also supported (py -3.12 app.py).
3. The browser opens automatically at http://127.0.0.1:8501.
   If it does not, enter the address manually. Ctrl+C stops the server.
   If port 8501 is busy, stop the other process first.
No pip packages, API key, or build step needed. Internet is required for live
APIs and the optional 3D globe. Locally the server binds only to localhost; on Railway (PORT set) it binds 0.0.0.0. See DEPLOY_RAILWAY.txt.

USING THE DASHBOARD
Search a city, state, or country; select the desired result from the list.
Alternatively enter latitude and longitude or click on the globe. The city,
state/region and country/territory fields display available geocoder metadata.
Country selections have no state. Regional results use reference coordinates,
not a region-wide average. Reverse lookup returns nearby mapped places, not
verified administrative boundaries; remote coordinates may have no place name.
Search and coordinate selection still operate when WebGL or the CDN fails.
Refresh retains the location and requests current data. Export JSON downloads
location metadata, raw responses, history, and API error information after the
selection has finished loading. Missing fields remain null or unavailable.

DATA AND INTERPRETATION
Open-Meteo weather and CAMS air-quality data are model estimates, not direct
monitoring-station observations. Grid-cell locations may differ from requested
coordinates. Historical weather is recent model output; AQI history is the mean
and peak of available hourly US AQI values for each of the prior 15 complete
local calendar days, not official station daily AQI. Counts show available
hourly timestamps. The 24-hour forecast starts at the next available hourly
model timestamp after the current model time. Missing values are not invented.
Search uses Open-Meteo/GeoNames and Photon/OpenStreetMap. Reverse uses Photon
within a bounded radius. Globe.gl (pinned version 2.46.2) and NASA Blue Marble
imagery are loaded from UNPKG; the map is not required for other features.

References:
https://open-meteo.com/en/docs
https://open-meteo.com/en/docs/air-quality-api
https://photon.komoot.io/
https://www.openstreetmap.org/copyright
https://globe.gl/

See TEST_REPORT.txt for verified checks and limitations.
