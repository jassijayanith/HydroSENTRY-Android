FloodLens AI - Geographic Flood-Report Intelligence

Overlay files:
  src/Admin.tsx
  src/Admin.css

Installation:
1. Stop the Vite website server (Ctrl+C in the website PowerShell window).
2. Make a backup of your current website\src\Admin.tsx and Admin.css.
3. Extract this ZIP into C:\Users\Dell\FloodLensAI\website and allow the two files to be replaced.
4. From the website folder, run: npm.cmd run build
5. If the build succeeds, start the website again: npm.cmd run dev -- --host 0.0.0.0
6. Open http://localhost:5173/admin, sign in, then select "Geographic risk map".

Notes:
- Leaflet is already a dependency in the existing website source package; no new package installation is required.
- The map uses OpenStreetMap tiles and therefore needs an internet connection to display the basemap.
- It reads the authenticated admin reports endpoint (up to 500 returned records) and plots only records with valid Sri Lanka GPS coordinates.
- Nearby report circles are approximate coordinate-cell groupings for visual exploration only, not flood boundaries or hydrological risk zones.
- Reported severity is community-submitted and may be unverified. This feature is not an official warning or predictive flood model.
- No backend or database changes are included.
