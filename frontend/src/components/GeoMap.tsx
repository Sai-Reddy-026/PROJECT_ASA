import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef, useState } from "react";
import type { FeatureCollection } from "geojson";
import type { Config, Incident } from "../types";
import { Notice } from "./UI";
let geography: Promise<FeatureCollection> | undefined;
function countries() {
  return (geography ??= fetch("/world.geojson")
    .then((r) => {
      if (!r.ok) throw Error();
      return r.json();
    })
    .catch((e) => {
      geography = undefined;
      throw e;
    }));
}
const colors: Record<string, string> = {
  Critical: "#ff5374",
  High: "#ffba52",
  Medium: "#a38aff",
  Low: "#52cfff",
};
type EventMarkerRecord = {
  marker: L.Marker;
  event: Incident;
  coordsKey: string;
  severity: string;
  selected: boolean;
  permanentTooltip: boolean;
  contentKey: string;
  tooltipEl: HTMLSpanElement;
  popupEl: HTMLDivElement;
};

function populateEventPopup(el: HTMLDivElement, event: Incident) {
  el.replaceChildren();
  const title = document.createElement("strong");
  title.textContent = event.category;
  const meta = document.createElement("div");
  meta.textContent = `${event.location} · ${event.severity} · ${event.status}`;
  const detail = document.createElement("small");
  detail.textContent = `Source IP ${event.ip} (${event.lat}, ${event.lng})`;
  el.append(title, meta, detail);
}

function resolveDisplayPositions(
  events: Incident[],
): Array<{ event: Incident; coords: L.LatLngTuple }> {
  const buckets = new Map<string, Incident[]>();
  const located = events.filter(
    (e): e is Incident & { lat: number; lng: number } =>
      e.lat !== null && e.lng !== null,
  );
  for (const e of located) {
    const key = `${e.lat.toFixed(4)},${e.lng.toFixed(4)}`;
    const list = buckets.get(key);
    if (list) list.push(e);
    else buckets.set(key, [e]);
  }
  const positioned: Array<{ event: Incident; coords: L.LatLngTuple }> = [];
  for (const e of located) {
    const key = `${e.lat.toFixed(4)},${e.lng.toFixed(4)}`;
    const group = buckets.get(key) || [e];
    if (group.length <= 1) {
      positioned.push({ event: e, coords: [e.lat, e.lng] });
      continue;
    }
    const sorted = [...group].sort((a, b) => a.id - b.id);
    const idx = sorted.findIndex((item) => item.id === e.id);
    const ring = Math.floor(idx / 8);
    const countOnRing = Math.min(sorted.length - ring * 8, 8);
    const angle = (2 * Math.PI * (idx % 8)) / countOnRing + ring * 0.35;
    const radius = 0.42 + ring * 0.28;
    const lat = Math.max(-84, Math.min(84, e.lat + Math.sin(angle) * radius));
    const lng = Math.max(-180, Math.min(180, e.lng + Math.cos(angle) * radius));
    positioned.push({ event: e, coords: [lat, lng] });
  }
  return positioned;
}

export default function GeoMap({
  events,
  config,
  onSelect,
  selected,
}: {
  events: Incident[];
  config: Config;
  onSelect: (e: Incident) => void;
  selected?: number;
}) {
  const host = useRef<HTMLDivElement>(null),
    map = useRef<L.Map | null>(null),
    routeLayer = useRef<L.LayerGroup | null>(null),
    markerLayer = useRef<L.LayerGroup | null>(null),
    serverMarker = useRef<{ marker: L.Marker; key: string } | null>(null),
    eventMarkers = useRef<Map<number, EventMarkerRecord>>(new Map()),
    lastRouteSig = useRef<string>(""),
    cb = useRef(onSelect),
    [error, E] = useState("");
  cb.current = onSelect;
  useEffect(() => {
    if (!host.current) return;
    const m = L.map(host.current, {
      minZoom: 1,
      maxZoom: 8,
      scrollWheelZoom: false,
      zoomSnap: 0.25,
      worldCopyJump: false,
      maxBounds: [
        [-86, -230],
        [86, 230],
      ],
    });
    map.current = m;
    routeLayer.current = L.layerGroup().addTo(m);
    markerLayer.current = L.layerGroup().addTo(m);
    m.fitBounds(
      [
        [-48, -133],
        [66, 137],
      ],
      { padding: [12, 14] },
    );
    m.attributionControl.setPrefix(false);
    m.attributionControl.addAttribution("Geography: Natural Earth");
    const base = m.createPane("countries");
    base.style.zIndex = "280";
    countries()
      .then((g) => {
        if (map.current === m)
          L.geoJSON(g, {
            pane: "countries",
            interactive: false,
            style: {
              fillColor: "#114875",
              fillOpacity: 0.93,
              color: "#4084aa",
              weight: 0.75,
            },
          }).addTo(m);
      })
      .catch(() => E("Geography could not load. Refresh to retry."));
    const ro = new ResizeObserver(() => m.invalidateSize());
    ro.observe(host.current);
    const markersRef = eventMarkers.current;
    return () => {
      ro.disconnect();
      markersRef.clear();
      serverMarker.current = null;
      routeLayer.current = null;
      markerLayer.current = null;
      lastRouteSig.current = "";
      m.remove();
      map.current = null;
    };
  }, []);
  useEffect(() => {
    const m = map.current,
      routes = routeLayer.current,
      markers = markerLayer.current;
    if (!m || !routes || !markers) return;

    const target: L.LatLngTuple | null =
      config.lat !== null && config.lng !== null
        ? [config.lat, config.lng]
        : null;
    const nextServerKey = target
      ? `${target[0]},${target[1]},${config.serverLocation || "Project"}`
      : "";
    if (!nextServerKey) {
      if (serverMarker.current) {
        serverMarker.current.marker.remove();
        serverMarker.current = null;
      }
    } else if (serverMarker.current?.key !== nextServerKey && target) {
      serverMarker.current?.marker.remove();
      const el = document.createElement("span");
      el.textContent =
        "Protected server · " + (config.serverLocation || "Project");
      const marker = L.marker(target, {
        icon: L.divIcon({
          className: "serverpin",
          html: "◆",
          iconSize: [24, 24],
          iconAnchor: [12, 12],
        }),
      })
        .bindTooltip(el, {
          permanent: true,
          direction: "top",
          offset: [0, -10],
          className: "geolabel protectedlabel",
        })
        .addTo(markers);
      serverMarker.current = { marker, key: nextServerKey };
    }

    const positioned = resolveDisplayPositions(events);
    const showPermanent = positioned.length <= 8;
    const activeIds = new Set(positioned.map(({ event }) => event.id));

    for (const [id, rec] of eventMarkers.current.entries()) {
      if (!activeIds.has(id)) {
        rec.marker.remove();
        eventMarkers.current.delete(id);
      }
    }

    const routeParts: string[] = [nextServerKey];
    for (const { event: e, coords: from } of positioned) {
      const coordsKey = `${from[0].toFixed(5)},${from[1].toFixed(5)}`,
        isSelected = e.id === selected,
        contentKey = `${e.category}|${e.severity}|${e.status}|${e.location}|${e.ip}`;
      routeParts.push(`${e.id}:${coordsKey}:${e.severity}:${isSelected ? 1 : 0}`);

      const existing = eventMarkers.current.get(e.id);
      if (existing) {
        existing.event = e;
        if (existing.coordsKey !== coordsKey) {
          existing.marker.setLatLng(from);
          existing.coordsKey = coordsKey;
        }
        if (existing.contentKey !== contentKey) {
          existing.tooltipEl.textContent = e.location;
          populateEventPopup(existing.popupEl, e);
          existing.contentKey = contentKey;
        }
        if (
          existing.severity !== e.severity ||
          existing.selected !== isSelected
        ) {
          const el = existing.marker.getElement();
          if (el) {
            el.classList.remove("critical", "high", "medium", "low", "selected");
            el.classList.add(e.severity.toLowerCase());
            if (isSelected) el.classList.add("selected");
          }
          existing.marker.setZIndexOffset(isSelected ? 1000 : 0);
          existing.severity = e.severity;
          existing.selected = isSelected;
        }
        if (existing.permanentTooltip !== showPermanent) {
          existing.marker.unbindTooltip();
          existing.marker.bindTooltip(existing.tooltipEl, {
            permanent: showPermanent,
            direction: "bottom",
            offset: [0, 7],
            className: "geolabel",
          });
          existing.permanentTooltip = showPermanent;
        }
        continue;
      }

      const tip = document.createElement("span");
      tip.textContent = e.location;
      const popupEl = document.createElement("div");
      popupEl.className = "geopopup-body";
      populateEventPopup(popupEl, e);

      const icon = L.divIcon({
        className:
          "eventpin " +
          e.severity.toLowerCase() +
          (isSelected ? " selected" : ""),
        iconSize: [14, 14],
        iconAnchor: [7, 7],
      });
      const marker = L.marker(from, {
        icon,
        title: e.location,
        alt: e.category,
        zIndexOffset: isSelected ? 1000 : 0,
      });
      const record: EventMarkerRecord = {
        marker,
        event: e,
        coordsKey,
        severity: e.severity,
        selected: isSelected,
        permanentTooltip: showPermanent,
        contentKey,
        tooltipEl: tip,
        popupEl,
      };
      marker
        .bindTooltip(tip, {
          permanent: showPermanent,
          direction: "bottom",
          offset: [0, 7],
          className: "geolabel",
        })
        .bindPopup(popupEl, {
          className: "geopopup",
          autoPan: false,
        })
        .on("click", () => cb.current(record.event))
        .addTo(markers);
      eventMarkers.current.set(e.id, record);
    }

    const nextRouteSig = routeParts.join(";");
    if (nextRouteSig !== lastRouteSig.current) {
      lastRouteSig.current = nextRouteSig;
      routes.clearLayers();
      if (target) {
        for (const { event: e, coords: from } of positioned) {
          const col = colors[e.severity] || "#66ddff";
          const endLng = from[1] + (((target[1] - from[1] + 540) % 360) - 180);
          const pts: L.LatLngTuple[] = Array.from({ length: 32 }, (_, i) => {
            const t = i / 31;
            return [
              Math.min(
                84,
                from[0] + (target[0] - from[0]) * t + Math.sin(Math.PI * t) * 10,
              ),
              from[1] + (endLng - from[1]) * t,
            ];
          });
          for (const offset of [-360, 0, 360])
            L.polyline(
              pts.map(([lat, lon]) => [lat, lon + offset] as L.LatLngTuple),
              {
                color: col,
                weight: e.id === selected ? 2 : 1,
                opacity: 0.9,
                dashArray: "5 6",
                className: "route",
                interactive: false,
              },
            ).addTo(routes);
        }
      }
    }
  }, [events, config, selected]);
  return (
    <>
      <Notice value={error} />
      <div
        className="geomap"
        ref={host}
        aria-label="Interactive world incident map"
      />
      <div className="legend">
        <span>
          <i className="dot critical" />
          Critical
        </span>
        <span>
          <i className="dot high" />
          High
        </span>
        <span>
          <i className="dot low" />
          Protected server
        </span>
        <small>Approximate origins</small>
      </div>
    </>
  );
}
