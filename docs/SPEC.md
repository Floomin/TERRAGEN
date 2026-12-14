TERRAGEN - TECHNICAL SPECIFICATION v0.1
 
1. GOAL
Offline Windows desktop app (single user) that procedurally generates a digital
terrain model (DTM) and related thematic layers inside a user-defined boundary,
exported as GIS layers. Primary use: GIS. Future: local simulations.
 
2. SCOPE / CONSTRAINTS
- Windows 10/11, offline-first (OSM/Google basemap optional; offline MBTiles/PMTiles supported).
- 2D map visualization only. No 3D rendering.
- Area sizes: from a few km2 to country scale.
- CRS: local metric or WGS84 (user choice). Core computes in a metric CRS (UTM/local projection).
- CPU by default; GPU optional (8 GB VRAM shared with local LLM).
- Python 3.14 (single supported version; reproducibility, NFR-1). GDAL is bundled in rasterio/pyogrio wheels (NFR-5).
 
3. TERMS
- Constraint: user-defined element (peak, river, lake, pinned object) the generator must honor. Flag: hard | soft.
- Tile/sector: grid cell at a pyramid level.
- Level L0-L4: detail level.
- Dependency graph: nodes (layer, level, tile) with content hashes for partial recompute.
 
4. INPUTS
4.1 Boundary: KML polygon, or contour derived from GeoTIFF imagery; manual draw/edit over basemap.
4.2 Anchor peaks: point + elevation; optional type (peak/plateau/saddle), influence radius, steepness, hard|soft.
4.3 Hydrology sketch: river lines (optional width/order/direction), lake polygons (optional water level), hard|soft.
4.4 Optional: user DEM (GeoTIFF) for terrain mode 1.
4.5 Generation parameters: global, per-zone (polygon), per-object.
 
5. FUNCTIONAL REQUIREMENTS
Project
 FR-1 Create/open/save project (folder: project.gpkg, rasters/, cache/, exports/).
 FR-2 Project CRS; reprojection on import/export.
 FR-3 Project seed; identical inputs -> identical output.
 FR-4 Edit history with undo/redo for constraints and parameters.
Terrain
 FR-5 Mode 1: import DEM, then modify (raise/lower, smooth, carve channel, add detail via noise/erosion).
 FR-6 Mode 2: full generation from parameters (ruggedness, roughness, base level, amplitude, erosion...) honoring peaks and sketches.
 FR-7 Hard peaks: elevation honored within a configurable tolerance.
 FR-8 Outputs: contours (configurable interval), spot heights; optional slope/aspect/hillshade rasters.
Hydrology
 FR-9  Depression filling, flow direction/accumulation, catchments.
 FR-10 Rivers: refine sketch via least-cost path, monotonic descent, auto-add tributaries (Strahler hierarchy per level).
 FR-11 Lakes: flat surface, shoreline, spillway/outlet.
 FR-12 If sketch contradicts terrain: adjust terrain (default) or warn with options.
Vegetation
 FR-13 Classes: forest, shrub, meadow, field; driven by elevation, slope, aspect, moisture, water proximity, soil.
Settlements
 FR-14 Conceptual polygons with basic attributes (type, area, estimated population).
 FR-15 Placement by suitability (slope, water, resources); used as nodes for road network.
Roads
 FR-16 Network via least-cost paths between settlements (cost: slope, crossings, vegetation, restricted zones); road classes; trails.
Resources
 FR-17 Surface resources: tied to vegetation/water/soil; polygons/points with attributes.
 FR-18 Subsurface resources (deeper than 1 m): POINTS with attributes (type, depth, estimated reserves, notes).
 FR-19 (Future, 3D module) Volumetric material structure (e.g. 100x100x100 m block). Out of current scope; keep extensible (separate module, query-by-point/area interface).
Hierarchical detail
 FR-20 Levels: L0 1:10,000,000; L1 1:1,000,000; L2 1:100,000; L3 1:10,000; L4 1:1,000 (count and grid step configurable per project).
 FR-21 Each level splits into child sectors (N x M, user-defined, ~10); user selects sectors to refine.
 FR-22 Child consistent with parent: preserve means and large-scale forms; add detail only above parent's frequency band.
 FR-23 Lazy generation: detailed levels built only for selected sectors.
 FR-24 Seamless sector borders (halo overlap + stitching).
Parameters / local regeneration
 FR-25 Parameter levels: global -> zone -> object; more local overrides more general.
 FR-26 Select area (polygon/sectors) and choose which layers/parameters to regenerate.
 FR-27 Pinned and manually edited objects remain constraints on regeneration.
 FR-28 Changing object parameters (river, road, settlement) propagates via dependent layers.
Layer coupling
 FR-29 Dependency order: terrain -> hydrology -> climate/moisture -> geology/soil -> vegetation -> resources -> settlements -> roads. Reverse influences (road/river alter terrain) only via constraints; no cycles.
 FR-30 Node hash = params + input hashes + constraints in area (with halo); recompute only dirty nodes, reuse cache.
 FR-31 Tile seed = hash(project seed, layer, level, tile id).
Attributes
 FR-32 Objects carry descriptive attributes (no external classifier binding); extensible schema stored in project.
Export
 FR-33 One layer per generation category.
 FR-34 Formats: GeoPackage, Shapefile, File Geodatabase (GDAL OpenFileGDB); rasters GeoTIFF/COG.
 FR-35 Export CRS selectable; handle Shapefile limits (field name length, encoding).
Local AI (optional)
 FR-36 LM Studio via local OpenAI-compatible API (localhost). App must fully work without it.
 FR-37 Functions: text -> JSON parameters (Pydantic validation, user confirmation on selected area), object descriptions/names, explanation of results from generation log, preset suggestions.
 FR-38 AI never modifies data automatically and never generates terrain.
UI
 FR-39 2D map (MapLibre GL JS / OpenLayers): layers, styling, measurements.
 FR-40 Draw/edit tools: peaks, river lines, lake/zone polygons, boundary, sector selection.
 FR-41 Parameter panel (global/zone/object), progress, cancellation of background jobs, log.
 
6. NON-FUNCTIONAL
 NFR-1 Determinism and reproducibility.
 NFR-2 Background generation with progress and cancel; UI never blocks.
 NFR-3 Target speed (verify on prototype): L0-L1 seconds; L2 sector tens of seconds; L3-L4 sector minutes.
 NFR-4 Tile-based processing; never load whole large rasters into memory.
 NFR-5 Offline; Windows installer without manual GDAL/Python setup.
 NFR-6 Core tests: determinism, level consistency, hard-constraint compliance, no seams, graph invalidation.
 NFR-7 Core decoupled from UI via FastAPI so parts can be rewritten in another language.
 
7. ARCHITECTURE
Tauri + React/TypeScript UI <-> FastAPI (localhost) <-> Python core
(NumPy, Numba, SciPy, Shapely, GeoPandas, GDAL/Rasterio, pyproj).
Core modules: constraints, terrain, hydrology, climate_geology, vegetation,
resources, settlements, roads, graph, tiles, io, llm.
Storage: project.gpkg (vectors, attributes, constraints, parameters, graph, log);
rasters/L{k}/{x}_{y}.tif; cache/ (by hash); exports/.
 
8. STAGES
 S1 Skeleton: project, KML/GeoTIFF import, boundary, CRS, tile pyramid, map.
 S2 Terrain: both modes, peaks/sketches as constraints, contours/spot heights, export.
 S3 Hydrology: flow, rivers/lakes/catchments, hierarchy.
 S4 Dependency graph, local regeneration, pinned objects, zone parameters.
 S5 Vegetation, resources (points), settlements (polygons), roads.
 S6 Multi-level detail to 1:1000, lazy generation, stitching.
 S7 Attributes, presets, LM Studio integration, SHP/FileGDB export, optimization.
 S8 (future) 3D material module; simulations.
 First build the riskiest prototype: boundary + peaks + river sketch -> L0 terrain
 -> hydrology -> refine one sector one level down.
 
9. PROTOTYPE ACCEPTANCE CRITERIA
 - Hard peak elevations match inputs within tolerance.
 - Sketched rivers descend monotonically; lakes are flat.
 - Sector refinement preserves parent means and major river positions.
 - Adjacent sectors have no seams.
 - Same seed -> identical output.
 - Zone edit recomputes only affected graph nodes.
 - Export opens in QGIS without errors.
 
10. OUT OF SCOPE (current version)
 3D visualization and volumetric material generation; simulations; external
 classifier/standard binding; multi-user/server.
 
11. OPEN QUESTIONS
 - Grid step per level (tentative 0.2-0.5 mm at map scale).
 - Attribute lists per category.
 - Hard-constraint tolerance.
 - Terrain presets (taiga, steppe, mountains...).
 - Map styling / print layouts (if needed).
