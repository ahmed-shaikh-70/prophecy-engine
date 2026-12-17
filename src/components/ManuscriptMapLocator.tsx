import React, { useEffect, useMemo, useState } from 'react';
import {
  Building2,
  ExternalLink,
  Globe,
  MapPin,
  Navigation,
} from 'lucide-react';
import { geoNaturalEarth1, geoPath, geoGraticule10 } from 'd3-geo';
import { feature } from 'topojson-client';
import type { GeometryCollection, Topology } from 'topojson-specification';
import worldAtlas from 'world-atlas/countries-110m.json';
import type { PhysicalManuscriptLocation } from '../types/prophecy';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

export interface ManuscriptMapLocatorProps {
  locations?: PhysicalManuscriptLocation[];
}

interface ProjectedMarker {
  loc: PhysicalManuscriptLocation;
  rawX: number;
  rawY: number;
  displayX: number;
  displayY: number;
  clustered: boolean;
}

const MAP_WIDTH = 960;
const MAP_HEIGHT = 460;
const CLUSTER_RADIUS_PX = 14;

function hasValidCoordinates(loc: PhysicalManuscriptLocation): loc is PhysicalManuscriptLocation & {
  latitude: number;
  longitude: number;
} {
  return (
    typeof loc.latitude === 'number' &&
    Number.isFinite(loc.latitude) &&
    loc.latitude >= -90 &&
    loc.latitude <= 90 &&
    typeof loc.longitude === 'number' &&
    Number.isFinite(loc.longitude) &&
    loc.longitude >= -180 &&
    loc.longitude <= 180
  );
}

function formatPlace(city?: string | null, country?: string | null): string {
  return [city?.trim(), country?.trim()].filter(Boolean).join(', ');
}

export const ManuscriptMapLocator: React.FC<ManuscriptMapLocatorProps> = ({ locations = [] }) => {
  const [selectedLocId, setSelectedLocId] = useState<string>(locations[0]?.id || '');
  const [activePillarFilter, setActivePillarFilter] = useState<string>('all');

  useEffect(() => {
    setActivePillarFilter('all');
    setSelectedLocId(locations[0]?.id || '');
  }, [locations]);

  const { countryPaths, graticulePath, spherePath, projection } = useMemo(() => {
    const proj = geoNaturalEarth1().fitExtent(
      [
        [12, 12],
        [MAP_WIDTH - 12, MAP_HEIGHT - 12],
      ],
      { type: 'Sphere' }
    );
    const pathGen = geoPath(proj);
    const topo = worldAtlas as unknown as Topology<{ countries: GeometryCollection }>;
    const countries = feature(topo, topo.objects.countries);

    return {
      projection: proj,
      spherePath: pathGen({ type: 'Sphere' }) || '',
      graticulePath: pathGen(geoGraticule10()) || '',
      countryPaths: countries.features.map((feat, idx) => ({
        id: String(feat.id ?? idx),
        d: pathGen(feat) || '',
      })),
    };
  }, []);

  const filteredLocations = useMemo(() => {
    if (!locations || locations.length === 0) return [];
    return activePillarFilter === 'all'
      ? locations
      : locations.filter((l) => l.associatedPillar === activePillarFilter);
  }, [locations, activePillarFilter]);

  const projectedMarkers = useMemo<ProjectedMarker[]>(() => {
    const rawPoints: { loc: PhysicalManuscriptLocation; rawX: number; rawY: number }[] = [];
    for (const loc of filteredLocations) {
      if (!hasValidCoordinates(loc)) continue;
      const projected = projection([loc.longitude, loc.latitude]);
      if (!projected) continue;
      rawPoints.push({ loc, rawX: projected[0], rawY: projected[1] });
    }

    const visited = new Array<boolean>(rawPoints.length).fill(false);
    const result: ProjectedMarker[] = [];

    for (let i = 0; i < rawPoints.length; i++) {
      if (visited[i]) continue;
      const queue = [i];
      visited[i] = true;
      const clusterIndices: number[] = [];

      while (queue.length > 0) {
        const current = queue.shift()!;
        clusterIndices.push(current);
        for (let j = 0; j < rawPoints.length; j++) {
          if (visited[j]) continue;
          const dist = Math.hypot(
            rawPoints[current].rawX - rawPoints[j].rawX,
            rawPoints[current].rawY - rawPoints[j].rawY
          );
          if (dist <= CLUSTER_RADIUS_PX) {
            visited[j] = true;
            queue.push(j);
          }
        }
      }

      clusterIndices.sort((a, b) => a - b);

      if (clusterIndices.length === 1) {
        const p = rawPoints[clusterIndices[0]];
        result.push({
          loc: p.loc,
          rawX: p.rawX,
          rawY: p.rawY,
          displayX: Math.max(24, Math.min(MAP_WIDTH - 24, p.rawX)),
          displayY: Math.max(20, Math.min(MAP_HEIGHT - 20, p.rawY)),
          clustered: false,
        });
      } else {
        const cx =
          clusterIndices.reduce((sum, itemIdx) => sum + rawPoints[itemIdx].rawX, 0) /
          clusterIndices.length;
        const cy =
          clusterIndices.reduce((sum, itemIdx) => sum + rawPoints[itemIdx].rawY, 0) /
          clusterIndices.length;

        clusterIndices.forEach((pointIdx, idx) => {
          const p = rawPoints[pointIdx];
          const ring = Math.floor(idx / 6);
          const itemsInRing = Math.min(6, clusterIndices.length - ring * 6);
          const radius = 12 + 4 * ring;
          const angleOffset = ring % 2 === 1 ? Math.PI / Math.max(itemsInRing, 1) : 0;
          const angle =
            (2 * Math.PI * (idx % 6)) / Math.max(itemsInRing, 1) +
            angleOffset -
            Math.PI / 2;

          result.push({
            loc: p.loc,
            rawX: p.rawX,
            rawY: p.rawY,
            displayX: Math.max(
              24,
              Math.min(MAP_WIDTH - 24, cx + radius * Math.cos(angle))
            ),
            displayY: Math.max(
              20,
              Math.min(MAP_HEIGHT - 20, cy + radius * Math.sin(angle))
            ),
            clustered: true,
          });
        });
      }
    }

    return result;
  }, [filteredLocations, projection]);

  if (!locations || locations.length === 0) return null;

  const selectedLoc =
    filteredLocations.find((l) => l.id === selectedLocId) || filteredLocations[0] || null;

  const safeGoogleMapsUrl = selectedLoc
    ? sanitizeHttpUrl(selectedLoc.googleMapsUrl)
    : undefined;
  const safeDigitalScanUrl = selectedLoc
    ? sanitizeHttpUrl(selectedLoc.digitalScanUrl)
    : undefined;

  const getPillarColor = (pillar: string) => {
    switch (pillar) {
      case 'academic':
        return 'text-emerald-400 bg-emerald-950/80 border-emerald-700/60';
      case 'historical':
        return 'text-sky-400 bg-sky-950/80 border-sky-700/60';
      case 'scriptural':
        return 'text-amber-400 bg-amber-950/80 border-amber-700/60';
      default:
        return 'text-purple-400 bg-purple-950/80 border-purple-700/60';
    }
  };

  const selectedPlace = selectedLoc ? formatPlace(selectedLoc.city, selectedLoc.country) : '';
  const selectedShelfmark = selectedLoc?.shelfmark?.trim() || '';
  const selectedHasCoords = selectedLoc ? hasValidCoordinates(selectedLoc) : false;

  return (
    <section
      aria-label="Physical Manuscript and Artifact Repositories"
      className="rounded-xl border border-stone-800 bg-stone-900/70 p-6 space-y-6"
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-stone-800 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Globe className="w-5 h-5 text-amber-400" />
            <h3 className="font-display font-bold text-xl text-stone-100">
              Physical Manuscript &amp; Artifact Repositories
            </h3>
          </div>
          <p className="text-xs text-stone-400 font-sans mt-0.5">
            Repositories and archives backed by retrieved metadata for this inquiry.
          </p>
        </div>

        {/* Filter buttons with visible focus styles */}
        <div
          role="group"
          aria-label="Filter repositories by lens"
          className="flex items-center gap-1.5 p-1 bg-stone-950 border border-stone-800 rounded-lg text-xs overflow-x-auto"
        >
          <button
            type="button"
            onClick={() => setActivePillarFilter('all')}
            aria-pressed={activePillarFilter === 'all'}
            className={`px-2.5 py-1 rounded text-xs transition-colors whitespace-nowrap font-medium cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 ${
              activePillarFilter === 'all'
                ? 'bg-amber-600 text-stone-100'
                : 'text-stone-400 hover:text-stone-200'
            }`}
          >
            All Archives ({locations.length})
          </button>
          {['historical', 'esoteric', 'scriptural', 'academic'].map((p) => (
            <button
              type="button"
              key={p}
              onClick={() => setActivePillarFilter(p)}
              aria-pressed={activePillarFilter === p}
              className={`px-2.5 py-1 rounded text-xs capitalize transition-colors whitespace-nowrap font-medium cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 ${
                activePillarFilter === p
                  ? 'bg-amber-600 text-stone-100'
                  : 'text-stone-400 hover:text-stone-200'
              }`}
            >
              {p}
            </button>
          ))}
        </div>
      </div>

      {/* Interactive Global Cartographic Projection (only when at least one marker is geocoded) */}
      {projectedMarkers.length > 0 && (
        <div className="relative w-full aspect-[960/460] bg-stone-950 rounded-xl border border-stone-800/90 overflow-hidden shadow-inner">
          <svg
            viewBox={`0 0 ${MAP_WIDTH} ${MAP_HEIGHT}`}
            className="w-full h-full block pointer-events-none"
            role="img"
            aria-label="World map showing physical manuscript and artifact repositories"
          >
            <path
              d={spherePath}
              fill="rgba(12, 10, 9, 0.9)"
              stroke="rgba(217, 119, 6, 0.25)"
              strokeWidth={1}
            />
            <path
              d={graticulePath}
              fill="none"
              stroke="rgba(217, 119, 6, 0.12)"
              strokeWidth={0.6}
            />
            <g>
              {countryPaths.map((country) => (
                <path
                  key={country.id}
                  d={country.d}
                  fill="rgba(87, 83, 78, 0.38)"
                  stroke="rgba(168, 162, 158, 0.28)"
                  strokeWidth={0.5}
                />
              ))}
            </g>
            {/* Dashed leader lines for declustered nearby markers */}
            <g>
              {projectedMarkers
                .filter((m) => m.clustered)
                .map((m) => (
                  <g key={`leader-${m.loc.id}`}>
                    <line
                      x1={m.rawX}
                      y1={m.rawY}
                      x2={m.displayX}
                      y2={m.displayY}
                      stroke="rgba(251, 191, 36, 0.55)"
                      strokeWidth={1.1}
                      strokeDasharray="2.5 2.5"
                    />
                    <circle cx={m.rawX} cy={m.rawY} r={2.2} fill="rgba(251, 191, 36, 0.8)" />
                  </g>
                ))}
            </g>
          </svg>

          {/* Filtered Geolocation Markers Projected via d3-geo */}
          {projectedMarkers.map(({ loc, displayX, displayY }) => {
            const xPct = (displayX / MAP_WIDTH) * 100;
            const yPct = (displayY / MAP_HEIGHT) * 100;
            const isSelected = selectedLoc?.id === loc.id;
            const place = formatPlace(loc.city, loc.country);

            return (
              <button
                type="button"
                key={loc.id}
                onClick={() => setSelectedLocId(loc.id)}
                aria-pressed={isSelected}
                style={{
                  left: `${xPct}%`,
                  top: `${yPct}%`,
                }}
                className="absolute -translate-x-1/2 -translate-y-1/2 group z-20 rounded-full focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 cursor-pointer"
                title={place ? `${loc.institutionName} (${place})` : loc.institutionName}
                aria-label={
                  place
                    ? `Inspect ${loc.institutionName} in ${place}`
                    : `Inspect ${loc.institutionName}`
                }
              >
                <div className="relative flex items-center justify-center">
                  {isSelected && (
                    <span className="absolute w-7 h-7 rounded-full bg-amber-500/40 animate-ping" />
                  )}
                  <div
                    className={`w-5 h-5 rounded-full flex items-center justify-center shadow-lg transition-all duration-200 border ${
                      isSelected
                        ? 'bg-amber-500 text-stone-950 border-amber-300 scale-125 z-30'
                        : 'bg-stone-800 text-amber-300 border-stone-600 hover:scale-115'
                    }`}
                  >
                    <MapPin className="w-3 h-3" />
                  </div>
                </div>

                <div className="pointer-events-none absolute left-1/2 -translate-x-1/2 bottom-full mb-1.5 hidden group-hover:block group-focus-visible:block bg-stone-950 text-stone-200 text-[10px] font-mono px-2 py-1 rounded border border-stone-700 whitespace-nowrap shadow-xl z-40">
                  <span className="text-amber-400 font-semibold">{loc.institutionName}</span>
                  {place && <span className="text-stone-400 block">{place}</span>}
                </div>
              </button>
            );
          })}

          {/* Map Legend */}
          <div className="absolute bottom-2 left-3 text-[10px] font-mono text-stone-400 bg-stone-950/85 px-2.5 py-1 rounded border border-stone-800/80">
            <span>
              Natural Earth · Plotting {projectedMarkers.length} of {filteredLocations.length}{' '}
              repositories
            </span>
          </div>
        </div>
      )}

      {/* Selected Manuscript Detail Inspector Card */}
      {selectedLoc ? (
        <div className="p-5 rounded-xl bg-stone-950/80 border border-stone-800 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4 border-b border-stone-800/80 pb-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2 flex-wrap">
                <span
                  className={`text-[10px] font-mono px-2 py-0.5 rounded border uppercase tracking-wider ${getPillarColor(
                    selectedLoc.associatedPillar
                  )}`}
                >
                  {selectedLoc.associatedPillar} archive
                </span>
                {selectedShelfmark && (
                  <span className="text-xs font-mono text-amber-300 font-semibold px-2 py-0.5 rounded bg-amber-950/40 border border-amber-800/50">
                    Shelfmark: {selectedShelfmark}
                  </span>
                )}
              </div>
              <h4 className="font-serif font-bold text-xl text-stone-100 pt-1">
                {selectedLoc.manuscriptName}
              </h4>
              <p className="text-xs text-stone-300 font-sans flex items-center gap-1.5 flex-wrap">
                <Building2 className="w-3.5 h-3.5 text-stone-400 shrink-0" />
                <strong className="text-stone-200">{selectedLoc.institutionName}</strong>
                {selectedPlace && <span>— {selectedPlace}</span>}
              </p>
            </div>

            {/* Direct Google Maps & Scan Links */}
            {(safeGoogleMapsUrl || safeDigitalScanUrl) && (
              <div className="flex items-center gap-2 shrink-0 flex-wrap">
                {safeGoogleMapsUrl && (
                  <a
                    href={safeGoogleMapsUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-stone-100 text-xs font-semibold rounded-lg transition-colors font-sans shadow-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
                  >
                    <Navigation className="w-3.5 h-3.5" />
                    <span>View on Map</span>
                  </a>
                )}

                {safeDigitalScanUrl && (
                  <a
                    href={safeDigitalScanUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-stone-800 hover:bg-stone-700 text-stone-200 text-xs font-medium rounded-lg transition-colors border border-stone-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    <span>Open Source</span>
                  </a>
                )}
              </div>
            )}
          </div>

          {/* Significance & Access Status */}
          {(selectedLoc.historicalSignificance ||
            selectedLoc.accessStatus ||
            selectedHasCoords) && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5 text-xs">
              {selectedLoc.historicalSignificance && (
                <div className="md:col-span-2 p-3 rounded-lg bg-stone-900/70 border border-stone-800/90 space-y-1">
                  <span className="text-[10px] font-mono uppercase tracking-wider text-amber-400/90 block">
                    Historical &amp; Textual Significance
                  </span>
                  <p className="text-stone-300 leading-relaxed font-sans">
                    {selectedLoc.historicalSignificance}
                  </p>
                </div>
              )}

              {(selectedLoc.accessStatus || selectedHasCoords) && (
                <div className="p-3 rounded-lg bg-stone-900/70 border border-stone-800/90 space-y-1">
                  <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block">
                    Preservation &amp; Location
                  </span>
                  {selectedLoc.accessStatus && (
                    <p className="text-stone-300 leading-relaxed font-sans font-medium">
                      {selectedLoc.accessStatus}
                    </p>
                  )}
                  {selectedHasCoords && selectedLoc.latitude != null && selectedLoc.longitude != null && (
                    <div className="pt-1 text-[11px] font-mono text-stone-500">
                      Coords: {selectedLoc.latitude.toFixed(4)}°, {selectedLoc.longitude.toFixed(4)}°
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="p-4 rounded-xl bg-stone-950/60 border border-stone-800 text-xs font-mono text-stone-400 text-center">
          No archival repositories match the selected lens filter. Select "All Archives" to view
          all locations.
        </div>
      )}

      {/* Repository Cards Grid */}
      {filteredLocations.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 pt-2">
          {filteredLocations.map((loc) => {
            const isSelected = selectedLoc?.id === loc.id;
            const place = formatPlace(loc.city, loc.country);
            const shelfmark = loc.shelfmark?.trim() || '';
            return (
              <button
                type="button"
                key={loc.id}
                onClick={() => setSelectedLocId(loc.id)}
                aria-pressed={isSelected}
                className={`p-3.5 rounded-lg border text-left cursor-pointer transition-all space-y-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 ${
                  isSelected
                    ? 'bg-amber-950/30 border-amber-500/80 shadow-md ring-1 ring-amber-500/40'
                    : 'bg-stone-950/60 border-stone-800 hover:border-stone-700 hover:bg-stone-900/60'
                }`}
              >
                <div className="flex items-center justify-between gap-2 text-[10px] font-mono">
                  <span
                    className={`px-1.5 py-0.2 rounded border uppercase ${getPillarColor(
                      loc.associatedPillar
                    )}`}
                  >
                    {loc.associatedPillar}
                  </span>
                  {place && <span className="text-stone-400 truncate">{place}</span>}
                </div>
                <h5 className="font-serif font-bold text-sm text-stone-100 leading-snug line-clamp-1">
                  {loc.manuscriptName}
                </h5>
                <p className="text-[11px] text-stone-400 font-sans line-clamp-1">
                  {loc.institutionName}
                  {shelfmark ? (
                    <>
                      {' '}
                      · <span className="font-mono text-amber-300/90">{shelfmark}</span>
                    </>
                  ) : null}
                </p>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
};
