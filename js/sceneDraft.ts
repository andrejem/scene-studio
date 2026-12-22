// Added by andrejem (2026): the scene that is being edited, and what is sent to the backend for it.
// No React here: the same input always gives the same payload (tests: sceneDraft.test.ts).

import {HaTargetSelectorValue} from "./components/hass/selectors/HaTargetSelector";
import {LampPower, SceneLight} from "./components/LampDetails";
import {ColorRules, cleanRules} from "./components/CoverRules";
import {DEFAULT_TUNABLES, MUSIC_PRESET_ID, MusicSettings, SavedScene, Tunables, tunablesToCall} from "./tunables";

type PerLight<T> = {[entityId: string]: T};

export type SceneDraft = {
    scene?: SavedScene,          // set when an existing scene is edited
    name: string,
    areaId?: string,
    presetId: string,
    targets: HaTargetSelectorValue,
    tun: Tunables,
    exclude: Array<string>,
    keepGroups: Array<string>,
    optional: Array<string>,
    lightBrightness: PerLight<number>,
    lightPower?: Record<string, LampPower>,
    lightEffects?: PerLight<string>,
    /** WLED preset per light (4.0) */
    lightPresets?: PerLight<string>,
    music?: MusicSettings,
    gradient?: boolean,
    skipCycle?: boolean,
    /** room canvas (4.0): colors by the place of the lights, direction a dynamic scene moves the picture in */
    spatial?: {direction?: number, colors?: "preset" | "picture"} | null
};

/** Everything the editor can change, with a value for every setting. */
export type EditedScene = {
    name: string,
    /** a new scene is named after room and preset until the name is typed by hand */
    nameAuto: boolean,
    areaId?: string,
    presetId: string,
    targets: HaTargetSelectorValue,
    tun: Tunables,
    exclude: Array<string>,
    keepGroups: Array<string>,
    optional: Array<string>,
    lightBrightness: PerLight<number>,
    lightPower: Record<string, LampPower>,
    lightEffects: PerLight<string>,
    lightPresets: PerLight<string>,
    music: MusicSettings,
    gradient: boolean,
    skipCycle: boolean,
    /** room canvas on, and where a dynamic scene moves the picture to */
    spatial: boolean,
    direction: number,
    /** room canvas (4.7): the lights take colors of the preset (default) or of the picture itself */
    pictureColors: boolean
};

export type PatchScene = (change: Partial<EditedScene>) => void;

const NO_MUSIC: MusicSettings = {media_player: "", auto_start: "never", when_on: false};

export const EMPTY_SCENE: EditedScene = {
    name: "", nameAuto: false, presetId: "", targets: {}, tun: {...DEFAULT_TUNABLES}, exclude: [], keepGroups: [], optional: [],
    lightBrightness: {}, lightPower: {}, lightEffects: {}, lightPresets: {}, music: NO_MUSIC, gradient: true, skipCycle: false,
    spatial: false, direction: 0, pictureColors: false
};

/** The editor opens with this draft. */
export function editScene(draft: SceneDraft): EditedScene {
    return {
        name: draft.name,
        nameAuto: !draft.scene && !draft.name,
        areaId: draft.areaId,
        presetId: draft.presetId,
        targets: draft.targets ?? {},
        tun: {...draft.tun},
        exclude: draft.exclude,
        keepGroups: draft.keepGroups,
        optional: draft.optional,
        lightBrightness: draft.lightBrightness,
        lightPower: {...draft.lightPower},
        lightEffects: {...draft.lightEffects},
        lightPresets: {...draft.lightPresets},
        music: {...NO_MUSIC, ...draft.music},
        gradient: draft.gradient !== false,
        skipCycle: !!draft.skipCycle,
        spatial: !!draft.spatial,
        direction: draft.spatial?.direction ?? 0,
        pictureColors: draft.spatial?.colors === "picture"
    };
}

/** Draft for a saved scene that is edited. */
export function draftFromScene(scene: SavedScene, tun: Tunables, areaId: string | undefined): SceneDraft {
    return {
        scene,
        name: scene.name,
        areaId,
        presetId: scene.preset_id,
        targets: scene.targets ?? {},
        tun,
        exclude: scene.exclude ?? [],
        keepGroups: scene.keep_groups ?? [],
        optional: scene.optional ?? [],
        lightBrightness: scene.light_brightness ?? {},
        lightPower: scene.light_power,
        lightEffects: scene.light_effects ?? {},
        lightPresets: scene.light_presets ?? {},
        music: scene.music,
        gradient: scene.gradient,
        skipCycle: !!scene.skip_cycle,
        spatial: scene.spatial
    };
}

const filled = <T extends object>(values: T): T | undefined => (Object.keys(values).length > 0 ? values : undefined);

/** Service and payload that put the scene on its lights. Only settings that differ from the default are sent. */
export function sceneCall(scene: EditedScene, sceneLights: Array<SceneLight>): {service: string, payload: any} {
    const {service, payload} = tunablesToCall(scene.presetId, scene.targets, scene.tun);
    const {exclude, optional, lightBrightness} = scene;

    const brightness: PerLight<number> = {};
    Object.entries(lightBrightness).forEach(([id, value]) => {
        if (!exclude.includes(id) && typeof value === "number" && value >= 0 && value <= 100) {
            brightness[id] = Math.round(value);
        }
    });
    const effects: PerLight<string> = {};
    const wled: PerLight<string> = {};
    sceneLights.forEach(light => {
        const id = light.entity_id;
        if (exclude.includes(id) || optional.includes(id) || lightBrightness[id] === 0) {
            return;
        }
        const wledPreset = scene.lightPresets[id] ?? "";
        const effect = (scene.lightEffects[id] ?? "").trim();
        if (wledPreset && (light.preset_list ?? []).includes(wledPreset)) {
            wled[id] = wledPreset;
        } else if (effect && (light.effect_list ?? []).includes(effect)) {
            effects[id] = effect;
        }
    });

    const extra: any = {
        exclude: exclude.length > 0 ? exclude : undefined,
        keep_groups: scene.keepGroups.length > 0 ? scene.keepGroups : undefined,
        optional: optional.length > 0 ? optional : undefined,
        light_brightness: filled(brightness),
        light_power: filled(Object.fromEntries(Object.entries(scene.lightPower).filter(([id]) => !exclude.includes(id)))),
        gradient: scene.gradient ? undefined : false,
        light_presets: filled(wled),
        light_effects: filled(effects),
        spatial: scene.spatial ? {direction: scene.direction, ...(scene.pictureColors ? {colors: "picture"} : {})} : undefined
    };
    Object.keys(extra).forEach(key => extra[key] !== undefined && (payload[key] = extra[key]));
    return {service, payload};
}

function musicPayload(scene: EditedScene, sceneLights: Array<SceneLight>): any {
    const {music, exclude} = scene;
    const controlled = sceneLights.filter(light => !exclude.includes(light.entity_id));
    // roles and rules only for lights that are (still) part of the scene
    const roles = Object.fromEntries(
        Object.entries(music.roles ?? {}).filter(([id]) => controlled.some(light => light.entity_id === id)));
    const colorRules = cleanRules((music.color_rules ?? {}) as ColorRules, controlled);
    return {
        auto_start: music.auto_start ?? "never",
        when_on: music.auto_start !== "never" && !!music.when_on,
        resume: !!music.resume,
        keep_on: !!music.keep_on,
        focus: music.focus ?? 100,
        ...(filled(roles) ? {roles} : {}),
        ...(filled(colorRules) ? {color_rules: colorRules} : {}),
        ...(music.media_player ? {media_player: music.media_player} : {})
    };
}

/** Payload of scene_studio.save_scene. */
export function savePayload(scene: EditedScene, sceneLights: Array<SceneLight>, sceneId: string): any {
    const {service, payload} = sceneCall(scene, sceneLights);
    return {
        ...payload,
        id: sceneId,
        name: scene.name.trim(),
        dynamic: service === "start_dynamic_scene",
        ...(scene.skipCycle ? {skip_cycle: true} : {}),  // left out by step_room_scene (3.13)
        ...(scene.presetId === MUSIC_PRESET_ID ? {music: musicPayload(scene, sceneLights)} : {})
    };
}
