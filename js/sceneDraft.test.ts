// What the scene editor and the Presets tab send to the backend.

import {describe, expect, it} from "vitest";
import {SceneLight} from "./components/LampDetails";
import {EMPTY_SCENE, EditedScene, draftFromScene, editScene, savePayload, sceneCall} from "./sceneDraft";
import {DEFAULT_TUNABLES, MUSIC_PRESET_ID, sceneToTunables, stripRoomName, targetsAreaId} from "./tunables";

const LIGHTS = [
    {entity_id: "light.a", name: "A", optional: false, effect_list: ["Fire", "Rain"], preset_list: []},
    {entity_id: "light.b", name: "B", optional: false, effect_list: ["Fire"], preset_list: ["Evening"]},
    {entity_id: "light.c", name: "C", optional: false, effect_list: [], preset_list: []}
] as unknown as Array<SceneLight>;

const scene = (change: Partial<EditedScene> = {}): EditedScene => ({
    ...EMPTY_SCENE, name: " Evening ", presetId: "preset", targets: {area_id: "living"}, ...change
});
const payload = (change: Partial<EditedScene> = {}) => sceneCall(scene(change), LIGHTS).payload;

describe("sceneCall", () => {
    it("sends only what differs from the default", () => {
        expect(sceneCall(scene(), LIGHTS)).toEqual({
            service: "apply_preset",
            payload: {preset_id: "preset", targets: {area_id: "living"}, shuffle: DEFAULT_TUNABLES.shuffle, smart_shuffle: false}
        });
    });

    it("starts a dynamic scene, a range is always sorted", () => {
        const tun = {...DEFAULT_TUNABLES, dynamic: true, dynamicPerLight: true, dynamicIntervalMin: 60, dynamicIntervalMax: 20};
        const {service, payload: sent} = sceneCall(scene({tun}), LIGHTS);
        expect(service).toBe("start_dynamic_scene");
        expect([sent.interval_min, sent.interval_max]).toEqual([20, 60]);
        expect(sent.shuffle).toBeUndefined();
    });

    it("leaves settings of excluded lights out", () => {
        const sent = payload({
            exclude: ["light.a"], lightBrightness: {"light.a": 10, "light.c": 0}, lightPower: {"light.a": "on", "light.c": "off"},
            lightEffects: {"light.a": "Fire"}
        });
        expect(sent.exclude).toEqual(["light.a"]);
        expect(sent.light_brightness).toEqual({"light.c": 0});
        expect(sent.light_power).toEqual({"light.c": "off"});
        expect(sent.light_effects).toBeUndefined();
    });

    it("sends effects and WLED presets only if the light has them, a preset wins", () => {
        const sent = payload({
            lightEffects: {"light.a": "Fire", "light.b": "Fire", "light.c": "Fire"}, lightPresets: {"light.b": "Evening", "light.a": "Gone"}
        });
        expect(sent.light_effects).toEqual({"light.a": "Fire"});
        expect(sent.light_presets).toEqual({"light.b": "Evening"});
        expect(payload({lightEffects: {"light.a": "Fire"}, optional: ["light.a"]}).light_effects).toBeUndefined();
        expect(payload({lightEffects: {"light.a": "Fire"}, lightBrightness: {"light.a": 0}}).light_effects).toBeUndefined();
    });

    it("sends the room canvas only when it is on", () => {
        expect(payload({direction: 90, pictureColors: true}).spatial).toBeUndefined();
        expect(payload({spatial: true, direction: 90}).spatial).toEqual({direction: 90});
        expect(payload({spatial: true, pictureColors: true}).spatial).toEqual({direction: 0, colors: "picture"});
    });
});

describe("savePayload", () => {
    it("has id, trimmed name and mode", () => {
        expect(savePayload(scene({skipCycle: true}), LIGHTS, "id1")).toMatchObject({id: "id1", name: "Evening", dynamic: false, skip_cycle: true});
        expect(savePayload(scene(), LIGHTS, "id1").music).toBeUndefined();
    });

    it("keeps roles and rules only for lights of the scene", () => {
        const music = {
            media_player: "", auto_start: "never" as const, when_on: true,
            roles: {"light.a": "main", "light.gone": "accent", "light.c": "accent"},
            color_rules: {"light.a": [{colors: ["red"], effect: "Fire"}], "light.gone": [{colors: ["red"], effect: "Fire"}]}
        };
        const sent = savePayload(scene({presetId: MUSIC_PRESET_ID, music: music as any, exclude: ["light.c"]}), LIGHTS, "id1").music;
        expect(sent).toEqual({
            auto_start: "never", when_on: false, resume: false, keep_on: false, focus: 100,
            roles: {"light.a": "main"}, color_rules: {"light.a": [{colors: ["red"], effect: "Fire"}]}
        });
    });

    it("gives a saved scene back unchanged when nothing is edited", () => {
        const saved = {
            id: "id1", name: "Evening", dynamic: true, preset_id: MUSIC_PRESET_ID, targets: {area_id: ["living"]},
            brightness: 120, saturation: -20, brighten_deep: true, lighten_deep: 30, expand_groups: true, interval: 45, transition: 4,
            exclude: ["light.c"], keep_groups: ["light.group"], optional: ["light.b"], gradient: false, light_brightness: {"light.a": 40},
            light_effects: {"light.a": "Rain"}, spatial: {direction: 180, colors: "picture"}, skip_cycle: true,
            music: {media_player: "any", auto_start: "follow", when_on: true, resume: false, keep_on: true, focus: 40, roles: {"light.a": "accent"}}
        } as any;
        const edited = editScene(draftFromScene(saved, sceneToTunables(saved), "living"));
        expect(savePayload(edited, LIGHTS, saved.id)).toEqual(saved);
    });
});

describe("rooms", () => {
    it("shortens scene names below the heading of their room", () => {
        expect(stripRoomName("Living room Evening", "Living room")).toBe("Evening");
        expect(stripRoomName("Living roomy", "Living room")).toBe("Living roomy");
    });

    it("finds the one room of the targets", () => {
        const hass = {entities: {"light.a": {area_id: "living"}, "light.b": {device_id: "d"}}, devices: {d: {area_id: "living"}}};
        expect(targetsAreaId(hass, {entity_id: ["light.a", "light.b"]})).toBe("living");
        expect(targetsAreaId(hass, {area_id: ["a", "b"]})).toBeUndefined();
    });
});
