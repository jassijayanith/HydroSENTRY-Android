# FloodLens AI v0.4.0 — Geographic Intelligence Update

## Included
- Numbered nearby-report clusters on the Leaflet map.
- Expandable list of individual reports inside each cluster.
- Severe / Moderate / Low counts for each cluster.
- Separate list of reports without valid Sri Lankan GPS coordinates.
- District-by-district GPS report totals and severity breakdown.
- Automatic refresh every 30 seconds while Analytics or Geographic Risk Map is visible.
- Existing login, report review queue, audit history, analytics and public/admin API contracts retained.

## Install
1. Extract this ZIP into the FloodLensAI project root (the folder that contains `website`, `frontend`, and `backend`).
2. Open PowerShell in that project root.
3. Run:

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass
   .\FloodLens_AI_v0.4.0\Install-FloodLens-v0.4.0.ps1
   ```

   If you extracted the ZIP contents directly so the installer is in the project root, run:

   ```powershell
   .\Install-FloodLens-v0.4.0.ps1
   ```

The installer backs up the existing `website\src\Admin.tsx`, installs the replacement, and runs `npm.cmd run build`. If the build fails, it restores the previous file automatically.

## Important
This is an update overlay package, not a full copy of the entire FloodLensAI project. It contains the complete replacement `Admin.tsx` and installer because the current project upload supplied for this update was `Admin.tsx` only. Existing `Admin.css`, API helpers, backend and mobile app are left unchanged.

Cluster groupings use approximate 1 km coordinate cells. They are visualization aids, not flood boundaries, hydrological risk zones, official warnings, or predictive risk assessments. Only reports with valid coordinates in Sri Lanka's approximate bounding area are plotted. All returned reports remain visible in the no-GPS list if they cannot be mapped.
