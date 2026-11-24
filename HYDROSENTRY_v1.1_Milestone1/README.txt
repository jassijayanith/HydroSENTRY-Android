HYDROSENTRY v1.1 — MILESTONE 1
Public reporting improvements

INCLUDED
- Interactive Leaflet/OpenStreetMap location picker in the web report form.
- Click the map to set the report coordinates and location method.
- Move the marker by clicking a different map location.
- Keep marker synchronized with GPS and manual coordinate fields.
- Clear selected coordinates from the form.
- Show a local preview and file size for selected evidence photographs.
- Preserve existing photo upload, offline queue, report payload, and API routes.
- Backend root metadata reports version 1.1.0.

INSTALL
1. Stop the Vite and FastAPI servers with Ctrl+C.
2. Extract the entire ZIP into C:\Users\Dell\FloodLensAI, merging folders if asked.
3. Open PowerShell in C:\Users\Dell\FloodLensAI.
4. Run:
   powershell -ExecutionPolicy Bypass -File .\Install-HYDROSENTRY-v1.1-M1.ps1
5. If the production build succeeds, restart the backend and website using your normal commands.

The installer backs up the three target files and automatically restores them if the website build fails.

NOTES
- The map uses OpenStreetMap tiles and therefore needs an internet connection to display map tiles.
- Coordinates remain optional; the existing manual/GPS workflows are retained.
- The source archive supplied for this milestone did not include tsconfig.json, vite.config.ts, index.html, or node_modules. Therefore, a complete independent production build could not be run in this environment. The installer performs the production build on the user's full project and rolls back on failure.
- No database schema or existing API route is changed in this milestone.
