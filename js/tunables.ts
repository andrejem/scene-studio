// Added by andrejem (2026): settings of a preset application (once or dynamic) and their conversion
// to the apply_preset / start_dynamic_scene service calls and from saved scenes

import {HaTargetSelectorValue} from "./components/hass/selectors/HaTargetSelector";

export const DEFAULT_TUNABLES = {
    expandGroups: false,
    shuffle: false,
    smartShuffle: false,
    customBrightness: false,
    customBrightnessValue: 128,
    customTransition: false,
    customTransitionValue: 60,
    // color intensity (3.5): -100 paler .. 0 as the preset .. 100 vivid
    saturation: 0,
    // deep colors (3.9): more brightness and/or some white for colors that give little light
    brightenDeep: false,
    lightenDeep: 0,

    dynamic: false,
    dynamicTransitionValue: 45,
    dynamicIntervalValue: 60,
    dynamicPerLight: false,
    dynamicIntervalMin: 20,
    dynamicIntervalMax: 60,
    dynamicTransitionMin: 5,
    dynamicTransitionMax: 15,
};

export type Tunables = typeof DEFAULT_TUNABLES;
export type TunableKey = keyof Tunables;
export type SetTunable = <K extends TunableKey>(key: K, value: Tunables[K]) => void;

export type SavedScene = {
    id: string,
    name: string,
    preset_id: string,
    targets: HaTargetSelectorValue,
    dynamic: boolean,
    music?: MusicSettings,
    daytime?: DaytimeSceneSettings,
    [key: string]: any
};

/** Built-in preset "Time of day": the scene stands for another saved scene per phase (added in 3.7). */
export const DAYTIME_PRESET_ID = "d4a1f7c0-6b3e-4e52-8c1d-2f9a7b5e0c63";
export type DaytimePhase = "day" | "dusk" | "night";
export const PHASES: Array<DaytimePhase> = ["day", "dusk", "night"];
/** One limit: the sun passes this elevation, not before "earliest" and at the latest at "latest" (HH:MM). */
export type DaytimeRule = {elevation: number | null, earliest: string | null, latest: string | null};
// Extra time windows (3.11): a name, evening or morning, and a limit like the built-in phases
export type DaytimeWindow = DaytimeRule & {id: string, name: string, direction: "evening" | "morning"};
export type DaytimeConfig = {[phase in DaytimePhase]: DaytimeRule} & {windows?: Array<DaytimeWindow>};
export type DaytimeState = {
    phase: string,
    config: DaytimeConfig,
    next: Array<{phase: string, at: string}>,
    order?: Array<string>,
    following: Array<string>
};
/** Settings of a time of day scene: the id of a saved scene per phase (day, dusk, night, windows), follow = change with the phase. */
export type DaytimeSceneSettings = {day?: string, dusk?: string, night?: string, follow?: boolean, cycle?: boolean, [window: string]: string | boolean | undefined};

/** Built-in preset "Music": the colors come from the album cover of a speaker (added in 3.2). */
export const MUSIC_PRESET_ID = "b1c7e3d2-2f4a-4c39-9d7e-6a1f0c5e8b42";

/** Settings of a music scene; without media_player the speaker of the scene's room is used,
 * "any" follows whichever speaker is playing (3.5). */
export const MEDIA_PLAYER_ANY = "any";

export type MusicSettings = {
    media_player?: string,
    auto_start?: "never" | "follow" | "always",
    when_on?: boolean,
    /** lights off and on again while the music plays: continue the music scene (3.5.1, default off) */
    resume?: boolean,
    /** which colors of the cover count (3.6): 100 = the most vivid ones (default), 0 = the largest areas */
    focus?: number,
    /** lights that show only the main color or only the accent colors of the cover (3.6) */
    /** (4.1) the lights stay on when the music stops, the scene waits for the music */
    keep_on?: boolean,
    roles?: {[entityId: string]: "main" | "accent"},
    /** effects / WLED presets by cover color (4.0): rules per light */
    color_rules?: {[entityId: string]: Array<{colors: Array<string>, effect?: string, preset?: string}>}
};

export const toList = (value: any): Array<string> => {
    if (value === undefined || value === null || value === "") {
        return [];
    }
    return Array.isArray(value) ? value : [value];
};

export const hasTargets = (targets: HaTargetSelectorValue | undefined): boolean => {
    // "exclude" (Home Assistant 2026.11) only leaves lights out, on its own it is no target
    return Object.entries(targets ?? {}).some(([k, v]: [string, any]) => k !== "exclude" && (Array.isArray(v) ? v.length > 0 : !!v));
};

/** Service and payload that apply a preset with these settings (same as the panel always did). */
export function tunablesToCall(presetId: string, targets: HaTargetSelectorValue, tun: Tunables): {service: string, payload: any} {
    let payload: any = {
        preset_id: presetId,
        targets: targets,
        brightness: tun.customBrightness ? tun.customBrightnessValue : undefined,
        saturation: tun.saturation ? Math.round(tun.saturation) : undefined,
        brighten_deep: tun.brightenDeep ? true : undefined,
        lighten_deep: tun.lightenDeep ? Math.round(tun.lightenDeep) : undefined,
        expand_groups: tun.expandGroups ? true : undefined,
    };
    let service: string;

    if (tun.dynamic) {
        if (tun.dynamicPerLight) {
            payload = {
                ...payload,
                interval_min: Math.min(tun.dynamicIntervalMin, tun.dynamicIntervalMax),
                interval_max: Math.max(tun.dynamicIntervalMin, tun.dynamicIntervalMax),
                transition_min: Math.min(tun.dynamicTransitionMin, tun.dynamicTransitionMax),
                transition_max: Math.max(tun.dynamicTransitionMin, tun.dynamicTransitionMax)
            };
        } else {
            payload = {
                ...payload,
                transition: tun.dynamicTransitionValue,
                interval: tun.dynamicIntervalValue
            };
        }
        service = "start_dynamic_scene";
    } else {
        payload = {
            ...payload,
            shuffle: tun.shuffle,
            smart_shuffle: tun.smartShuffle,
            transition: tun.customTransition ? tun.customTransitionValue : undefined,
        };
        service = "apply_preset";
    }

    Object.keys(payload).forEach(k => payload[k] === undefined && delete payload[k]);
    return {service, payload};
}

/** Settings of a saved scene, for the scene editor. */
export function sceneToTunables(scene: SavedScene): Tunables {
    const tun: Tunables = {...DEFAULT_TUNABLES};
    const has = (key: string) => scene[key] !== undefined && scene[key] !== null;

    tun.customBrightness = has("brightness");
    if (has("brightness")) {
        tun.customBrightnessValue = scene.brightness;
    }
    tun.saturation = has("saturation") ? Number(scene.saturation) : 0;
    tun.brightenDeep = !!scene.brighten_deep;
    tun.lightenDeep = has("lighten_deep") ? Number(scene.lighten_deep) : 0;
    tun.expandGroups = !!scene.expand_groups;
    tun.dynamic = !!scene.dynamic;
    if (scene.dynamic) {
        tun.dynamicPerLight = ["interval_min", "interval_max", "transition_min", "transition_max"].some(has);
        if (tun.dynamicPerLight) {
            tun.dynamicIntervalMin = scene.interval_min ?? DEFAULT_TUNABLES.dynamicIntervalMin;
            tun.dynamicIntervalMax = scene.interval_max ?? DEFAULT_TUNABLES.dynamicIntervalMax;
            tun.dynamicTransitionMin = scene.transition_min ?? DEFAULT_TUNABLES.dynamicTransitionMin;
            tun.dynamicTransitionMax = scene.transition_max ?? DEFAULT_TUNABLES.dynamicTransitionMax;
        } else {
            tun.dynamicIntervalValue = scene.interval ?? DEFAULT_TUNABLES.dynamicIntervalValue;
            tun.dynamicTransitionValue = scene.transition ?? DEFAULT_TUNABLES.dynamicTransitionValue;
        }
    } else {
        tun.shuffle = !!scene.shuffle;
        tun.smartShuffle = !!scene.smart_shuffle;
        tun.customTransition = has("transition");
        if (has("transition")) {
            tun.customTransitionValue = scene.transition;
        }
    }
    return tun;
}

export const toPercent = (bri: number) => Math.round(bri * 100 / 255);
export const fromPercent = (pct: number) => Math.round(pct * 255 / 100);

export function readLocalStorage<T>(key: string, fallback: T): T {
    try {
        const item = window.localStorage.getItem(key);
        return item ? JSON.parse(item) : fallback;
    } catch {
        return fallback;
    }
}

export function newId(): string {
    try {
        if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
            return crypto.randomUUID();
        }
    } catch {
        /* not available without https */
    }
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, c => {
        const r = Math.random() * 16 | 0;
        return (c === "x" ? r : (r & 0x3 | 0x8)).toString(16);
    });
}

// ---- Home Assistant lookups ----

export function entityAreaId(hass: any, entityId: string | undefined): string | undefined {
    if (!entityId) {
        return undefined;
    }
    const entry = hass?.entities?.[entityId];
    if (!entry) {
        return undefined;
    }
    if (entry.area_id) {
        return entry.area_id;
    }
    return entry.device_id ? hass?.devices?.[entry.device_id]?.area_id ?? undefined : undefined;
}

export function sceneEntityId(hass: any, sceneId: string): string | undefined {
    for (const [entityId, state] of Object.entries<any>(hass?.states ?? {})) {
        if (entityId.startsWith("scene.") && state?.attributes?.saved_scene_id === sceneId) {
            return entityId;
        }
    }
    return undefined;
}

/** Room of a saved scene: area of its scene entity, else the one area its targets point to. */
export function sceneAreaId(hass: any, scene: SavedScene): string | undefined {
    const fromEntity = entityAreaId(hass, sceneEntityId(hass, scene.id));
    if (fromEntity) {
        return fromEntity;
    }
    return targetsAreaId(hass, scene.targets);
}

export function targetsAreaId(hass: any, targets: HaTargetSelectorValue | undefined): string | undefined {
    const areas = toList(targets?.area_id);
    if (areas.length === 1) {
        return areas[0];
    }
    if (areas.length > 1) {
        return undefined;
    }
    const entityAreas = new Set(toList(targets?.entity_id).map(e => entityAreaId(hass, e)));
    if (entityAreas.size === 1) {
        const [only] = Array.from(entityAreas);
        return only ?? undefined;
    }
    return undefined;
}

export const areaName = (hass: any, areaId: string | undefined): string => {
    if (!areaId) {
        return "";
    }
    return hass?.areas?.[areaId]?.name ?? areaId;
};

/** "Wohnzimmer Standard" shown as "Standard" below the heading "Wohnzimmer". */
export function stripRoomName(name: string, room: string): string {
    if (!room) {
        return name;
    }
    const lower = name.toLowerCase();
    const prefix = room.toLowerCase();
    if (lower.startsWith(prefix) && /^[\s\-–:·]/.test(name.slice(room.length))) {
        const rest = name.slice(room.length).replace(/^[\s\-–:·]+/, "");
        if (rest) {
            return rest;
        }
    }
    return name;
}

/** Short text for the chosen targets: "Wohnzimmer", "Küche, 2 lights" … */
export function targetSummary(hass: any, targets: HaTargetSelectorValue | undefined, nLights: (n: number) => string): string {
    const parts: Array<string> = [];
    toList((targets as any)?.floor_id).forEach(id => parts.push(hass?.floors?.[id]?.name ?? id));
    toList(targets?.area_id).forEach(id => parts.push(areaName(hass, id)));
    toList(targets?.device_id).forEach(id => {
        const dev = hass?.devices?.[id];
        parts.push(dev?.name_by_user ?? dev?.name ?? id);
    });
    toList((targets as any)?.label_id).forEach(id => parts.push(id));
    const entities = toList(targets?.entity_id);
    if (entities.length > 0 && entities.length <= 2) {
        entities.forEach(e => parts.push(hass?.states?.[e]?.attributes?.friendly_name ?? e));
    } else if (entities.length > 2) {
        parts.push(nLights(entities.length));
    }
    return parts.join(", ");
}

// pictures of the user's own presets come with a signed URL, built-in pictures are static files
export const presetImage = (preset: any): string | undefined => {
    if (!preset?.img) {
        return undefined;
    }
    return preset.img_url ?? "/assets/scene_studio/" + preset.img;
};
