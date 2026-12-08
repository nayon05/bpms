export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

/**
 * Map tiles. The default is the public OpenStreetMap tile server, which is fine for development and light internal use
 * but must not carry heavy production traffic (see its usage policy); point VITE_MAP_TILE_URL at your own or a licensed
 * tile server, or an offline one, for production. The CSP `img-src` must allow whatever host is configured.
 */
export const MAP_TILE_URL: string = import.meta.env.VITE_MAP_TILE_URL ?? "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const MAP_ATTRIBUTION: string = import.meta.env.VITE_MAP_ATTRIBUTION ?? "\u00a9 OpenStreetMap contributors";
