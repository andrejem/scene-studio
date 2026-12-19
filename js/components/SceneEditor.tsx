// Added by andrejem (2026): scene editor (full screen on phones, side panel on wide screens).
// Holds its own copy of the scene, so editing no longer depends on what the page currently shows.
// Replaces the former "last action" dialog: the scene entity id is shown for automations.
// A new scene is named after room and preset until a name is typed; the head stays below the
// status bar on iPhones (safe area).
// Music scenes (3.2): with the preset "Music" the colors come from the album cover of a speaker,
// the editor then shows the speaker and when the scene starts by itself.
// Gradient lamps (3.3): switch "all colors on gradient lamps", shown when the scene has such a lamp.

import React, {useEffect, useMemo, useRef, useState} from "react";
import HaIcon from "./hass/building_blocks/HaIcon";
import {HaTargetSelectorValue} from "./hass/selectors/HaTargetSelector";
import {Translate} from "../i18n";
import {Preset} from "../types";
import {RoomCanvas, RoomPlanDialog} from "./RoomCanvas";
import {BrightnessField, DeepColorsField, FocusField, MoreOptions, SaturationField, Section, Segmented, SwitchRow, TargetField, previewBrightness} from "./Controls";
import {LampDetail, LampList, LampPower, LampSettings, SceneLight, lampsSummary} from "./LampDetails";
import {ColorRule, ColorRules, CoverRuleDetail, CoverRuleList, canHaveRules, cleanRules} from "./CoverRules";
import {PresetTile} from "./PresetTile";
import {
    DAYTIME_PRESET_ID, DEFAULT_TUNABLES, MEDIA_PLAYER_ANY, MUSIC_PRESET_ID, MusicSettings, SavedScene, SetTunable, Tunables, areaName, hasTargets, newId, presetImage,
    sceneEntityId, toPercent, tunablesToCall
} from "../tunables";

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
    lightBrightness: {[entityId: string]: number},
    lightPower?: Record<string, LampPower>,
    lightEffects?: {[entityId: string]: string},
    /** WLED preset per light (4.0) */
    lightPresets?: {[entityId: string]: string},
    music?: MusicSettings,
    gradient?: boolean,
    skipCycle?: boolean,
    /** room canvas (4.0): colors by the place of the lights, direction a dynamic scene moves the picture in */
    spatial?: {direction?: number, colors?: "preset" | "picture"} | null
};

const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

export const SceneEditor: React.FunctionComponent<{
    hass: any,
    t: Translate,
    draft: SceneDraft | null,
    presets: Array<Preset>,
    favoritePresets: Array<string>,
    /** the preset "Time of day" was picked: it has its own editor */
    onDaytime?: (draft: SceneDraft) => void,
    onClose: () => void,
    onSaved: () => void
}> = ({hass, t, draft, presets, favoritePresets, onDaytime, onClose, onSaved}) => {
    const hassRef = useRef(hass);
    hassRef.current = hass;
    const isAdmin = !!hass?.user?.is_admin;

    const [name, setName] = useState("");
    // a new scene is named after room and preset until the name is typed by hand
    const [nameAuto, setNameAuto] = useState(false);
    const [areaId, setAreaId] = useState<string | undefined>(undefined);
    const [presetId, setPresetId] = useState("");
    const [targets, setTargets] = useState<HaTargetSelectorValue>({});
    const [tun, setTun] = useState<Tunables>({...DEFAULT_TUNABLES});
    const [exclude, setExclude] = useState<Array<string>>([]);
    const [keepGroups, setKeepGroups] = useState<Array<string>>([]);
    const [optional, setOptional] = useState<Array<string>>([]);
    const [lightBrightness, setLightBrightness] = useState<{[entityId: string]: number}>({});
    const [lightEffects, setLightEffects] = useState<{[entityId: string]: string}>({});
    const [music, setMusic] = useState<MusicSettings>({media_player: "", auto_start: "never", when_on: false});
    const [gradient, setGradient] = useState(true);
    const [skipCycle, setSkipCycle] = useState(false);
    const [spatial, setSpatial] = useState(false);
    const [direction, setDirection] = useState(0);
    // room canvas (4.7): the lights take colors of the preset (default) or of the picture itself
    const [pictureColors, setPictureColors] = useState(false);
    const [planOpen, setPlanOpen] = useState(false);
    const [planVersion, setPlanVersion] = useState(0);
    const [sceneLights, setSceneLights] = useState<Array<SceneLight>>([]);
    // expanding groups would change the lights (Hue rooms, groups with hidden members)
    const [expandable, setExpandable] = useState(false);
    const [lightPresets, setLightPresets] = useState<{[entityId: string]: string}>({});
    const [lightPower, setLightPower] = useState<Record<string, LampPower>>({});
    // sections of the editor that are open, and the light whose own mask is shown
    const [sections, setSections] = useState<{[key: string]: boolean}>({});
    const [lamp, setLamp] = useState<string | null>(null);
    // the mask of the light shows its rules by cover color instead of its details (music scenes)
    const [lampRules, setLampRules] = useState(false);
    const [picker, setPicker] = useState(false);
    const [search, setSearch] = useState("");
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);
    const [copied, setCopied] = useState(false);

    const open = draft !== null;
    const editing = draft?.scene;

    // take over the draft each time the editor opens
    useEffect(() => {
        if (!draft) {
            return;
        }
        setName(draft.name);
        setNameAuto(!draft.scene && !draft.name);
        setAreaId(draft.areaId);
        setPresetId(draft.presetId);
        setTargets(draft.targets ?? {});
        setTun({...draft.tun});
        setExclude(draft.exclude);
        setKeepGroups(draft.keepGroups);
        setOptional(draft.optional);
        setLightBrightness(draft.lightBrightness);
        setLightEffects({...(draft.lightEffects ?? {})});
        setMusic({media_player: "", auto_start: "never", when_on: false, ...(draft.music ?? {})});
        setGradient(draft.gradient !== false);
        setSkipCycle(!!draft.skipCycle);
        setSpatial(!!draft.spatial);
        setDirection(draft.spatial?.direction ?? 0);
        setPictureColors(draft.spatial?.colors === "picture");
        setLightPresets({...(draft.lightPresets ?? {})});
        setLightPower({...draft.lightPower});
        // a new music scene starts with its music settings open
        setSections({music: !draft.scene && draft.presetId === MUSIC_PRESET_ID});
        setLamp(null);
        setPicker(!draft.presetId);
        setSearch("");
        setError("");
        setBusy(false);
        setCopied(false);
    }, [draft]);

    // lights of the scene (resolved by the backend with the same rules as the services)
    useEffect(() => {
        if (!open || !hasTargets(targets)) {
            setSceneLights([]);
            setExpandable(false);
            return;
        }
        hass.callWS({
            type: "scene_studio/resolve_targets",
            targets: targets,
            exclude: exclude,
            keep_groups: keepGroups,
            expand_groups: tun.expandGroups,
            optional: optional
        }).then(result => {
            setSceneLights(result?.lights ?? []);
            setExpandable(!!result?.expandable);
        }).catch(() => {
            setSceneLights([]);
            setExpandable(false);
        });
    }, [open, targets, exclude, keepGroups, optional, tun.expandGroups]); // eslint-disable-line react-hooks/exhaustive-deps

    // close with Escape
    useEffect(() => {
        if (!open) {
            return;
        }
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "Escape") {
                if (picker && presetId) {
                    setPicker(false);
                } else if (lamp) {
                    setLamp(null);
                } else {
                    onClose();
                }
            }
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [open, picker, presetId, lamp, onClose]);

    const groupCandidates = useMemo(() => {
        const inScene = new Set(sceneLights.map(l => l.entity_id));
        return Object.values<any>(hass?.states ?? {})
            .filter((st: any) => {
                // Home Assistant groups list their members as entity_id, Zigbee2MQTT groups as group_entities
                const members = st?.attributes?.entity_id ?? st?.attributes?.group_entities;
                return st.entity_id.startsWith("light.") && Array.isArray(members) && members.length > 1 &&
                    !keepGroups.includes(st.entity_id) &&
                    members.every((m: string) => inScene.has(m));
            })
            .map((st: any) => ({entity_id: st.entity_id, name: st.attributes?.friendly_name ?? st.entity_id}));
    }, [hass?.states, sceneLights, keepGroups]); // eslint-disable-line react-hooks/exhaustive-deps

    const areas = useMemo(() => {
        return Object.values<any>(hass?.areas ?? {})
            .map(a => ({id: a.area_id, name: a.name}))
            .sort((a, b) => a.name.localeCompare(b.name));
    }, [hass?.areas]);

    // speakers: those of the scene's room first
    const speakers = useMemo(() => {
        const roomOf = (entityId: string) => {
            const entry = hass?.entities?.[entityId];
            return entry?.area_id ?? hass?.devices?.[entry?.device_id]?.area_id;
        };
        return Object.values<any>(hass?.states ?? {})
            .filter((st: any) => st.entity_id.startsWith("media_player."))
            .map((st: any) => ({
                entity_id: st.entity_id,
                name: st.attributes?.friendly_name ?? st.entity_id,
                here: !!areaId && roomOf(st.entity_id) === areaId
            }))
            .sort((a, b) => Number(b.here) - Number(a.here) || a.name.localeCompare(b.name));
    }, [hass?.states, hass?.entities, hass?.devices, areaId]); // eslint-disable-line react-hooks/exhaustive-deps

    const presetMap = useMemo(() => {
        const map: {[id: string]: Preset} = {};
        presets.forEach(p => {
            map[p.id] = p;
        });
        return map;
    }, [presets]);

    const pickerPresets = useMemo(() => {
        const q = search.trim().toLowerCase();
        // a scene that exists cannot become a time of day scene (and the other way round)
        const visible = presets.filter(p => !p.hidden && (p.id !== DAYTIME_PRESET_ID || !draft?.scene));
        const list = q ? visible.filter(p => p.name.toLowerCase().includes(q)) : visible;
        const fav = list.filter(p => favoritePresets.includes(p.id));
        return [...fav, ...list.filter(p => !favoritePresets.includes(p.id))];
    }, [presets, search, favoritePresets, draft]);

    // a new scene is named after room and preset (hooks before the early return below)
    useEffect(() => {
        if (!nameAuto || !presetId) {
            return;
        }
        const presetName = presetMap[presetId]?.name;
        if (presetName) {
            setName([areaName(hass, areaId), presetName].filter(Boolean).join(" "));
        }
    }, [nameAuto, presetId, areaId, presetMap]); // eslint-disable-line react-hooks/exhaustive-deps

    if (!open) {
        return null;
    }

    const set: SetTunable = (key, value) => setTun(prev => ({...prev, [key]: value}));
    const toggleIn = (list: Array<string>, setList: (v: Array<string>) => void, entityId: string) => {
        setList(list.includes(entityId) ? list.filter(e => e !== entityId) : [...list, entityId]);
    };
    const stateName = (entityId: string) => hass?.states?.[entityId]?.attributes?.friendly_name ?? entityId;

    const preset = presetMap[presetId];

    const entityId = editing ? sceneEntityId(hass, editing.id) : undefined;
    const musicOn = presetId === MUSIC_PRESET_ID;
    const canSave = !!name.trim() && !!presetId && hasTargets(targets) && !busy;

    const sceneCall = () => {
        const {service, payload} = tunablesToCall(presetId, targets, tun);
        if (exclude.length > 0) {
            payload.exclude = exclude;
        }
        if (keepGroups.length > 0) {
            payload.keep_groups = keepGroups;
        }
        if (optional.length > 0) {
            payload.optional = optional;
        }
        const perLight: {[entityId: string]: number} = {};
        Object.entries(lightBrightness).forEach(([e, value]) => {
            if (!exclude.includes(e) && typeof value === "number" && value >= 0 && value <= 100) {
                perLight[e] = Math.round(value);
            }
        });
        if (Object.keys(perLight).length > 0) {
            payload.light_brightness = perLight;
        }
        const power = Object.fromEntries(Object.entries(lightPower).filter(([id]) => !exclude.includes(id)));
        if (Object.keys(power).length > 0) {
            payload.light_power = power;
        }
        if (!gradient) {
            payload.gradient = false;
        }
        const effects: {[entityId: string]: string} = {};
        const wled: {[entityId: string]: string} = {};
        sceneLights.forEach(light => {
            if (exclude.includes(light.entity_id) || optional.includes(light.entity_id) || lightBrightness[light.entity_id] === 0) {
                return;
            }
            const wledPreset = lightPresets[light.entity_id] ?? "";
            const effect = (lightEffects[light.entity_id] ?? "").trim();
            if (wledPreset && (light.preset_list ?? []).includes(wledPreset)) {
                wled[light.entity_id] = wledPreset;
            } else if (effect && (light.effect_list ?? []).includes(effect)) {
                effects[light.entity_id] = effect;
            }
        });
        if (Object.keys(wled).length > 0) {
            payload.light_presets = wled;
        }
        if (Object.keys(effects).length > 0) {
            payload.light_effects = effects;
        }
        if (spatial) {
            payload.spatial = pictureColors ? {direction, colors: "picture"} : {direction};
        }
        return {service, payload};
    };

    const tryOnLights = () => {
        if (!presetId || !hasTargets(targets)) {
            setError(t("need_targets"));
            return;
        }
        setError("");
        const {service, payload} = sceneCall();
        hass.callService("scene_studio", service, payload).catch(err => setError(err?.message ?? String(err)));
    };

    // the scene entity shows up shortly after saving: then put it into the chosen room
    const assignArea = async (sceneId: string) => {
        if (!isAdmin) {
            return;
        }
        for (let i = 0; i < 20; i++) {
            const id = sceneEntityId(hassRef.current, sceneId);
            if (id) {
                const current = hassRef.current?.entities?.[id]?.area_id ?? undefined;
                if (current !== areaId) {
                    await hassRef.current.callWS({type: "config/entity_registry/update", entity_id: id, area_id: areaId ?? null});
                }
                return;
            }
            await sleep(250);
        }
    };

    const save = async (asNew: boolean) => {
        if (!name.trim()) {
            setError(t("name_required"));
            return;
        }
        if (!hasTargets(targets)) {
            setError(t("need_targets"));
            return;
        }
        const {service, payload: call} = sceneCall();
        const sceneId = editing && !asNew ? editing.id : newId();
        const payload: any = {
            ...call,
            id: sceneId,
            name: name.trim(),
            dynamic: service === "start_dynamic_scene"
        };
        if (skipCycle) {
            payload.skip_cycle = true;  // left out by step_room_scene (3.13)
        }
        if (musicOn) {
            payload.music = {
                auto_start: music.auto_start ?? "never",
                when_on: music.auto_start !== "never" && !!music.when_on,
                resume: !!music.resume,
                keep_on: !!music.keep_on,
                focus: music.focus ?? 100
            };
            // roles only for lights that are (still) part of the scene
            const roles: {[entityId: string]: string} = {};
            Object.entries(music.roles ?? {}).forEach(([e, role]) => {
                if (!exclude.includes(e) && sceneLights.some(l => l.entity_id === e)) {
                    roles[e] = role;
                }
            });
            if (Object.keys(roles).length > 0) {
                payload.music.roles = roles;
            }
            const colorRules = cleanRules((music.color_rules ?? {}) as ColorRules, sceneLights.filter(l => !exclude.includes(l.entity_id)));
            if (Object.keys(colorRules).length > 0) {
                payload.music.color_rules = colorRules;
            }
            if (music.media_player) {
                payload.music.media_player = music.media_player;
            }
        }
        setBusy(true);
        setError("");
        try {
            await hass.callService("scene_studio", "save_scene", payload);
            const areaChanged = !editing || asNew || areaId !== draft?.areaId;
            if (areaChanged) {
                await assignArea(sceneId).catch(() => {/* the scene is saved, only the room failed */});
            }
            onSaved();
            onClose();
        } catch (err: any) {
            setError(err?.message ?? String(err));
        } finally {
            setBusy(false);
        }
    };

    const remove = () => {
        if (!editing || !window.confirm(t("delete_confirm", {name: editing.name}))) {
            return;
        }
        hass.callService("scene_studio", "delete_saved_scene", {id: editing.id}).then(() => {
            onSaved();
            onClose();
        }).catch(err => setError(err?.message ?? String(err)));
    };

    const copyEntityId = () => {
        if (!entityId) {
            return;
        }
        const done = () => {
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
        };
        if (navigator.clipboard?.writeText) {
            navigator.clipboard.writeText(entityId).then(done).catch(() => {/* shown as text anyway */});
        } else {
            const area = document.createElement("textarea");
            area.value = entityId;
            document.body.appendChild(area);
            area.select();
            try {
                document.execCommand("copy");
                done();
            } finally {
                document.body.removeChild(area);
            }
        }
    };

    const advanced = !!hass?.userData?.showAdvanced;
    const hasGradient = sceneLights.some(l => l.gradient);
    const lamps: LampSettings = {
        exclude, optional, keepGroups, brightness: lightBrightness, power: lightPower,
        effects: lightEffects, presets: lightPresets, roles: music.roles ?? {}
    };
    const changeLamps = (next: Partial<LampSettings>) => {
        if (next.exclude) setExclude(next.exclude);
        if (next.optional) setOptional(next.optional);
        if (next.keepGroups) setKeepGroups(next.keepGroups);
        if (next.brightness) setLightBrightness(next.brightness);
        if (next.power) setLightPower(next.power);
        if (next.effects) setLightEffects(next.effects);
        if (next.presets) setLightPresets(next.presets);
        if (next.roles) setMusic({...music, roles: next.roles});
    };
    const ruleLights = sceneLights.filter(canHaveRules);
    const ruleLampCount = Object.keys(cleanRules((music.color_rules ?? {}) as ColorRules, sceneLights)).length;
    const toggleSection = (key: string) => setSections(prev => ({...prev, [key]: !prev[key]}));

    // closed sections say in one line what differs from the default
    const colorsSummary: Array<string> = [];
    if (tun.saturation) {
        colorsSummary.push(t("sum_intensity", {v: (tun.saturation > 0 ? "+" : "") + Math.round(tun.saturation)}));
    }
    if (tun.brightenDeep) {
        colorsSummary.push(t("sum_deep_brighter"));
    }
    if (tun.lightenDeep) {
        colorsSummary.push(t("sum_deep_lighten", {v: Math.round(tun.lightenDeep)}));
    }
    if (!tun.dynamic && tun.shuffle) {
        colorsSummary.push(t("sum_shuffle"));
    }
    if (hasGradient && !gradient) {
        colorsSummary.push(t("sum_gradient_off"));
    }
    const lampsBase = lampsSummary(t, lamps, sceneLights, musicOn);
    const lampsSum = tun.expandGroups
        ? (lampsBase === t("sum_default") ? t("sum_expanded") : lampsBase + " · " + t("sum_expanded"))
        : lampsBase;
    const flowSummary = tun.dynamic ?
        (tun.dynamicPerLight ?
            t("sum_interval_range", {a: tun.dynamicIntervalMin, b: tun.dynamicIntervalMax}) :
            (tun.dynamicIntervalValue !== DEFAULT_TUNABLES.dynamicIntervalValue || tun.dynamicTransitionValue !== DEFAULT_TUNABLES.dynamicTransitionValue ?
                t("sum_interval", {n: tun.dynamicIntervalValue}) : "")) :
        (tun.customTransition ? t("sum_transition", {n: tun.customTransitionValue}) : "");
    const musicSummary = [
        music.media_player === MEDIA_PLAYER_ANY ? t("music_player_any") :
            (music.media_player ? stateName(music.media_player) : t("music_player_auto")),
        t(music.auto_start === "follow" ? "music_auto_follow" : music.auto_start === "always" ? "music_auto_always" : "music_auto_never")
    ].join(" · ");

    return (
        <div className={"sp-overlay"} onClick={(e) => {
            if (e.target === e.currentTarget) {
                onClose();
            }
        }}>
            <div className={"sp-sheet"} role={"dialog"} aria-modal={"true"} aria-label={editing ? t("editor_edit") : t("editor_new")}>
                <div className={"sp-sheet-head"}>
                    {
                        (picker && presetId) || (!picker && lamp) ?
                            <button className={"sp-icon-btn"} aria-label={t("back")} onClick={() => (picker ? setPicker(false) : setLamp(null))}>
                                <HaIcon icon={"mdi:arrow-left"} size={24}/>
                            </button> :
                            <button className={"sp-icon-btn"} aria-label={t("close")} onClick={onClose}>
                                <HaIcon icon={"mdi:close"} size={24}/>
                            </button>
                    }
                    <div className={"sp-sheet-title"}>{picker ? t("choose_preset") : lamp ? stateName(lamp) : (editing ? t("editor_edit") : t("editor_new"))}</div>
                    {!picker && <button className={"sp-btn text"} onClick={tryOnLights}>{t("test")}</button>}
                </div>

                {
                    picker ?
                        <div className={"sp-sheet-body"}>
                            <label className={"sp-search"}>
                                <HaIcon icon={"mdi:magnify"} size={20}/>
                                <input type={"search"} placeholder={t("search")} value={search} onChange={(e) => setSearch(e.target.value)}/>
                            </label>
                            <div className={"sp-grid small"}>
                                {pickerPresets.map(p => (
                                    <PresetTile
                                        key={"pick_" + p.id}
                                        id={p.id}
                                        name={p.name}
                                        small
                                        active={p.id === presetId}
                                        imgSrc={presetImage(p)}
                                        onClick={(id) => {
                                            if (id === DAYTIME_PRESET_ID && onDaytime && draft && !editing) {
                                                onDaytime({...draft, name: nameAuto ? "" : name, areaId, targets});
                                                return;
                                            }
                                            setPresetId(id);
                                            setPicker(false);
                                        }}
                                    />
                                ))}
                            </div>
                            {pickerPresets.length === 0 && <div className={"sp-secondary"}>{t("no_results")}</div>}
                        </div> :
                        lamp && lampRules && sceneLights.some(l => l.entity_id === lamp) ?
                        <CoverRuleDetail
                            t={t}
                            light={sceneLights.find(l => l.entity_id === lamp)!}
                            rules={((music.color_rules ?? {})[lamp] ?? []) as Array<ColorRule>}
                            onChange={(rules) => setMusic({...music, color_rules: {...(music.color_rules ?? {}), [lamp]: rules}})}
                        /> :
                        lamp ?
                        <LampDetail
                            t={t}
                            entityId={lamp}
                            light={sceneLights.find(l => l.entity_id === lamp)}
                            settings={lamps}
                            music={musicOn}
                            sceneBrightness={toPercent(tun.customBrightness ? tun.customBrightnessValue : (preset?.bri ?? 255))}
                            onChange={changeLamps}
                        /> :
                        <div className={"sp-sheet-body"}>
                            <div className={"sp-preset-row"}>
                                {
                                    presetImage(preset) ?
                                        <img className={"sp-preset-thumb"} src={presetImage(preset)} alt={""}/> :
                                        <span className={"sp-preset-thumb"}/>
                                }
                                <div className={"sp-grow"}>
                                    <div className={"sp-secondary sp-small"}>{t("preset")}</div>
                                    <div className={"sp-strong"}>{preset?.name ?? t("unknown_preset")}</div>
                                </div>
                                <button className={"sp-btn text save-scene-preset"} onClick={() => setPicker(true)}>{t("change")}</button>
                            </div>

                            <label className={"sp-field"}>
                                <span className={"sp-field-label"}>{t("name")}</span>
                                <input
                                    className={"sp-input save-scene-name"}
                                    type={"text"}
                                    value={name}
                                    placeholder={t("name_placeholder")}
                                    onChange={(e) => {
                                        setName(e.target.value);
                                        setNameAuto(false);
                                    }}
                                    onKeyDown={(e) => {
                                        if (e.key === "Enter" && canSave) {
                                            save(false);
                                        }
                                    }}
                                />
                            </label>

                            <div className={"sp-field"}>
                                <span className={"sp-field-label"}>{t("room")}</span>
                                {
                                    isAdmin ?
                                        <div className={"sp-chips wrap"}>
                                            <button className={"sp-chip" + (!areaId ? " active" : "")} onClick={() => setAreaId(undefined)}>{t("room_none")}</button>
                                            {areas.map(a => (
                                                <button key={"area_" + a.id} className={"sp-chip" + (areaId === a.id ? " active" : "")} onClick={() => setAreaId(a.id)}>
                                                    {a.name}
                                                </button>
                                            ))}
                                        </div> :
                                        <div>{areaId ? areaName(hass, areaId) : t("room_none")}</div>
                                }
                            </div>

                            <TargetField hass={hass} t={t} value={targets} onChange={setTargets}/>

                            <BrightnessField
                                t={t}
                                enabled={tun.customBrightness}
                                value={tun.customBrightnessValue}
                                presetBri={preset?.bri}
                                onLive={(bri) => previewBrightness(
                                    hass,
                                    sceneLights.filter(l => !l.power_only && lightBrightness[l.entity_id] === undefined).map(l => l.entity_id),
                                    bri
                                )}
                                onChange={(enabled, value) => setTun(prev => ({...prev, customBrightness: enabled, customBrightnessValue: value}))}
                            />

                            <Segmented
                                options={[{value: "once", label: t("mode_once")}, {value: "dynamic", label: t("mode_dynamic")}]}
                                value={tun.dynamic ? "dynamic" : "once"}
                                onChange={(v) => set("dynamic", v === "dynamic")}
                            />

                            <div className={"sp-sections"}>
                                <div className={"sp-sections-hint"}>{t("sec_hint")}</div>
                                {
                                    musicOn &&
                                    <Section
                                        icon={"mdi:music-note"}
                                        label={t("sec_music")}
                                        summary={musicSummary}
                                        open={!!sections.music}
                                        onToggle={() => toggleSection("music")}
                                        className={"scene-music"}
                                    >
                                        <label className={"sp-field"}>
                                            <span className={"sp-field-label"}>{t("music_player")}</span>
                                            <select
                                                className={"sp-input scene-music-player"}
                                                value={music.media_player ?? ""}
                                                onChange={(e) => setMusic({...music, media_player: e.target.value})}
                                            >
                                                <option value={""}>{t("music_player_auto")}</option>
                                                <option value={MEDIA_PLAYER_ANY}>{t("music_player_any")}</option>
                                                {speakers.map(sp => (
                                                    <option key={"mp_" + sp.entity_id} value={sp.entity_id}>{sp.name}</option>
                                                ))}
                                            </select>
                                        </label>
                                        <span className={"sp-field-label"}>{t("music_auto")}</span>
                                        <Segmented
                                            className={"scene-music-auto"}
                                            options={[
                                                {value: "never", label: t("music_auto_never")},
                                                {value: "follow", label: t("music_auto_follow")},
                                                {value: "always", label: t("music_auto_always")}
                                            ]}
                                            value={music.auto_start ?? "never"}
                                            onChange={(v) => setMusic({...music, auto_start: v as MusicSettings["auto_start"]})}
                                        />
                                        <div className={"sp-secondary sp-small"}>
                                            {t(music.auto_start === "follow" ? "music_auto_help_follow" : music.auto_start === "always" ? "music_auto_help_always" : "music_auto_help_never")}
                                        </div>
                                        {
                                            music.auto_start !== "never" &&
                                            <SwitchRow
                                                label={t("music_when_on")}
                                                value={!!music.when_on}
                                                onChange={(v) => setMusic({...music, when_on: v})}
                                                indent
                                                className={"scene-music-when-on"}
                                            />
                                        }
                                        <SwitchRow
                                            label={t("music_resume")}
                                            sub={t(music.resume ? "music_resume_help_on" : "music_resume_help_off")}
                                            value={!!music.resume}
                                            onChange={(v) => setMusic({...music, resume: v})}
                                            className={"scene-music-resume"}
                                        />
                                        <SwitchRow
                                            label={t("music_keep_on")}
                                            sub={t(music.keep_on ? "music_keep_on_help" : "music_end_help")}
                                            value={!!music.keep_on}
                                            onChange={(v) => setMusic({...music, keep_on: v})}
                                            className={"scene-music-keep-on"}
                                        />
                                        <FocusField t={t} value={music.focus ?? 100} onChange={(v) => setMusic({...music, focus: v})}/>
                                    </Section>
                                }

                                {
                                    musicOn && ruleLights.length > 0 &&
                                    <Section
                                        icon={"mdi:auto-fix"}
                                        label={t("sec_cover_rules")}
                                        summary={ruleLampCount > 0 ? t("sum_n_rule_lamps", {n: ruleLampCount}) : t("sum_none")}
                                        plain={ruleLampCount === 0}
                                        open={!!sections.rules}
                                        onToggle={() => toggleSection("rules")}
                                        className={"scene-cover-rules-section"}
                                    >
                                        <CoverRuleList
                                            t={t}
                                            lights={ruleLights}
                                            rules={(music.color_rules ?? {}) as ColorRules}
                                            onOpen={(id) => {
                                                setLampRules(true);
                                                setLamp(id);
                                            }}
                                        />
                                    </Section>
                                }

                                <Section
                                    icon={"mdi:palette-outline"}
                                    label={t("sec_colors")}
                                    summary={colorsSummary.join(" · ") || t("sum_default")}
                                    plain={colorsSummary.length === 0}
                                    open={!!sections.colors}
                                    onToggle={() => toggleSection("colors")}
                                    className={"scene-colors"}
                                >
                                    <SaturationField t={t} value={tun.saturation} onChange={(v) => set("saturation", v)}/>
                                    <DeepColorsField
                                        t={t}
                                        brighten={tun.brightenDeep}
                                        lighten={tun.lightenDeep}
                                        onBrighten={(v) => set("brightenDeep", v)}
                                        onLighten={(v) => set("lightenDeep", v)}
                                    />
                                    {!tun.dynamic && <MoreOptions t={t} tun={tun} set={set} part={"colors"} advanced={advanced}/>}
                                    {
                                        hasGradient &&
                                        <SwitchRow
                                            label={t("gradient_switch")}
                                            sub={t("gradient_help")}
                                            value={gradient}
                                            onChange={setGradient}
                                            className={"scene-gradient"}
                                        />
                                    }
                                </Section>

                                {
                                    (sceneLights.length > 0 || exclude.length > 0) &&
                                    <Section
                                        icon={"mdi:lightbulb-multiple-outline"}
                                        label={t("sec_lamps")}
                                        summary={lampsSum}
                                        plain={lampsSum === t("sum_default")}
                                        open={!!sections.lamps}
                                        onToggle={() => toggleSection("lamps")}
                                        className={"save-scene-light-brightness"}
                                    >
                                        <LampList
                                            t={t}
                                            lights={sceneLights}
                                            settings={lamps}
                                            gradientOn={gradient}
                                            music={musicOn}
                                            nameOf={stateName}
                                            onOpen={(id) => {
                                                setLampRules(false);
                                                setLamp(id);
                                            }}
                                        />
                                        {
                                            (groupCandidates.length > 0 || expandable || tun.expandGroups) &&
                                            <div className={"sp-field"}>
                                                <span className={"sp-field-label"}>{t("groups_heading")}</span>
                                                <div className={"sp-options"}>
                                                    {
                                                        (expandable || tun.expandGroups) &&
                                                        <SwitchRow
                                                            label={t("expand_groups")}
                                                            sub={t("expand_groups_help")}
                                                            value={tun.expandGroups}
                                                            className={"expand-groups"}
                                                            onChange={v => set("expandGroups", v)}
                                                        />
                                                    }
                                                    {groupCandidates.map(group => (
                                                        <SwitchRow
                                                            key={"kg_" + group.entity_id}
                                                            label={group.name}
                                                            sub={t("as_one_light_help")}
                                                            value={false}
                                                            className={"scene-group-keep"}
                                                            onChange={() => toggleIn(keepGroups, setKeepGroups, group.entity_id)}
                                                        />
                                                    ))}
                                                </div>
                                            </div>
                                        }
                                    </Section>
                                }

                                <Section
                                    icon={"mdi:floor-plan"}
                                    label={t("sec_canvas")}
                                    summary={spatial ? t(pictureColors ? "sum_canvas_picture" : "sum_canvas_on") : t("sum_canvas_off")}
                                    plain={!spatial}
                                    open={!!sections.canvas}
                                    onToggle={() => toggleSection("canvas")}
                                    className={"scene-canvas"}
                                >
                                    <SwitchRow label={t("spatial_switch")} value={spatial} onChange={setSpatial} className={"scene-spatial"}/>
                                    {
                                        spatial &&
                                        <div className={"sp-field scene-spatial-colors"}>
                                            <span className={"sp-field-label"}>{t("spatial_colors")}</span>
                                            <Segmented
                                                options={[
                                                    {value: "preset", label: t("spatial_colors_preset")},
                                                    {value: "picture", label: t("spatial_colors_picture")}
                                                ]}
                                                value={pictureColors ? "picture" : "preset"}
                                                onChange={v => setPictureColors(v === "picture")}
                                            />
                                            <div className={"sp-secondary sp-small"}>
                                                {t(pictureColors ? "spatial_colors_picture_help" : "spatial_colors_preset_help")}
                                            </div>
                                        </div>
                                    }
                                    {
                                        spatial &&
                                        <RoomCanvas
                                            hass={hass}
                                            t={t}
                                            lights={sceneLights}
                                            areaId={areaId}
                                            image={preset && presetId !== MUSIC_PRESET_ID ? presetImage(preset) : undefined}
                                            moving={tun.dynamic}
                                            direction={direction}
                                            onDirection={setDirection}
                                            preview
                                            onOpenPlan={() => setPlanOpen(true)}
                                            version={planVersion}
                                            presetId={presetId !== MUSIC_PRESET_ID ? presetId : undefined}
                                            saturation={tun.saturation}
                                            pictureColors={pictureColors}
                                        />
                                    }
                                    {
                                        planOpen &&
                                        <RoomPlanDialog
                                            hass={hass}
                                            t={t}
                                            areaId={areaId}
                                            lights={sceneLights}
                                            image={preset && presetId !== MUSIC_PRESET_ID ? presetImage(preset) : undefined}
                                            onClose={() => {
                                                setPlanOpen(false);
                                                setPlanVersion(v => v + 1);
                                            }}
                                        />
                                    }
                                </Section>

                                <Section
                                    icon={"mdi:timer-outline"}
                                    label={t("sec_flow")}
                                    summary={flowSummary || t("sum_default")}
                                    plain={!flowSummary}
                                    open={!!sections.flow}
                                    onToggle={() => toggleSection("flow")}
                                    className={"scene-flow"}
                                >
                                    <MoreOptions t={t} tun={tun} set={set} part={"timing"} advanced={advanced}/>
                                </Section>

                                <Section
                                    icon={"mdi:gesture-tap-button"}
                                    label={t("sec_automation")}
                                    summary={skipCycle ? t("sum_skip") : t("sum_default")}
                                    plain={!skipCycle}
                                    open={!!sections.auto}
                                    onToggle={() => toggleSection("auto")}
                                    className={"scene-automation"}
                                >
                                    <SwitchRow
                                        label={t("skip_cycle")}
                                        sub={t("skip_cycle_help")}
                                        value={skipCycle}
                                        onChange={setSkipCycle}
                                        className={"scene-skip-cycle"}
                                    />
                                    <div className={"sp-automation"}>
                                        <HaIcon icon={"mdi:robot-outline"} size={20}/>
                                        <div className={"sp-grow"}>
                                            <div className={"sp-secondary sp-small"}>{t("use_in_automations")}</div>
                                            {
                                                entityId ?
                                                    <code className={"sp-entity-id"}>{entityId}</code> :
                                                    <div className={"sp-small"}>{t("entity_after_save")}</div>
                                            }
                                        </div>
                                        {
                                            entityId &&
                                            <button className={"sp-icon-btn scene-copy-id"} title={t("copy")} aria-label={t("copy")} onClick={copyEntityId}>
                                                <HaIcon icon={copied ? "mdi:check" : "mdi:content-copy"} size={20}/>
                                            </button>
                                        }
                                    </div>
                                </Section>
                            </div>

                            {error && <div className={"sp-error"}>{error}</div>}
                        </div>
                }

                {
                    !picker && lamp &&
                    <div className={"sp-sheet-foot"}>
                        <span className={"sp-grow"}/>
                        <button className={"sp-btn primary scene-light-done"} onClick={() => setLamp(null)}>{t("done")}</button>
                    </div>
                }
                {
                    !picker && !lamp &&
                    <div className={"sp-sheet-foot"}>
                        {
                            editing &&
                            <button className={"sp-btn danger save-scene-delete"} onClick={remove}>{t("delete")}</button>
                        }
                        <span className={"sp-grow"}/>
                        {
                            editing &&
                            <button className={"sp-btn text save-scene-as-new"} disabled={!canSave} onClick={() => save(true)}>{t("save_as_new")}</button>
                        }
                        <button className={"sp-btn primary save-scene-confirm"} disabled={!canSave} onClick={() => save(false)}>{t("save")}</button>
                    </div>
                }
            </div>
        </div>
    );
};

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
