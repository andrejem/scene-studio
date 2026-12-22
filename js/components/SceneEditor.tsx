// Added by andrejem (2026): scene editor (full screen on phones, side panel on wide screens).
// Holds its own copy of the scene, so editing no longer depends on what the page currently shows.
// Replaces the former "last action" dialog: the scene entity id is shown for automations.
// A new scene is named after room and preset until a name is typed; the head stays below the
// status bar on iPhones (safe area).
// Music scenes (3.2): with the preset "Music" the colors come from the album cover of a speaker,
// the editor then shows the speaker and when the scene starts by itself.
// Gradient lamps (3.3): switch "all colors on gradient lamps", shown when the scene has such a lamp.

// The scene itself is one object (js/sceneDraft.ts, also what is sent for it), the sections are in editor/.

import React, {useEffect, useMemo, useRef, useState} from "react";
import HaIcon from "./hass/building_blocks/HaIcon";
import {Translate} from "../i18n";
import {Preset} from "../types";
import {BrightnessField, MoreOptions, Section, Segmented, TargetField, previewBrightness} from "./Controls";
import {LampDetail, LampSettings, SceneLight} from "./LampDetails";
import {ColorRule, ColorRules, CoverRuleDetail, CoverRuleList, canHaveRules, cleanRules} from "./CoverRules";
import {AutomationSection} from "./editor/AutomationSection";
import {CanvasSection} from "./editor/CanvasSection";
import {ColorsSection} from "./editor/ColorsSection";
import {LampsSection} from "./editor/LampsSection";
import {MusicSection} from "./editor/MusicSection";
import {PresetPicker} from "./editor/PresetPicker";
import {EMPTY_SCENE, EditedScene, PatchScene, SceneDraft, editScene, savePayload, sceneCall} from "../sceneDraft";
import {
    DAYTIME_PRESET_ID, DEFAULT_TUNABLES, MUSIC_PRESET_ID, SetTunable, Tunables, areaName, hasTargets, newId, presetImage, sceneEntityId, toPercent
} from "../tunables";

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

    const [scene, setScene] = useState<EditedScene>(EMPTY_SCENE);
    const patch: PatchScene = (change) => setScene(prev => ({...prev, ...change}));
    const [sceneLights, setSceneLights] = useState<Array<SceneLight>>([]);
    // expanding groups would change the lights (Hue rooms, groups with hidden members)
    const [expandable, setExpandable] = useState(false);
    // sections of the editor that are open, and the light whose own mask is shown
    const [sections, setSections] = useState<{[key: string]: boolean}>({});
    const [lamp, setLamp] = useState<string | null>(null);
    // the mask of the light shows its rules by cover color instead of its details (music scenes)
    const [lampRules, setLampRules] = useState(false);
    const [picker, setPicker] = useState(false);
    const [search, setSearch] = useState("");
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);

    const {name, areaId, presetId, targets, tun, exclude, keepGroups, optional, lightBrightness, music} = scene;
    const open = draft !== null;
    const editing = draft?.scene;

    // take over the draft each time the editor opens
    useEffect(() => {
        if (!draft) {
            return;
        }
        setScene(editScene(draft));
        // a new music scene starts with its music settings open
        setSections({music: !draft.scene && draft.presetId === MUSIC_PRESET_ID});
        setLamp(null);
        setPicker(!draft.presetId);
        setSearch("");
        setError("");
        setBusy(false);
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

    const areas = useMemo(() => {
        return Object.values<any>(hass?.areas ?? {})
            .map(a => ({id: a.area_id, name: a.name}))
            .sort((a, b) => a.name.localeCompare(b.name));
    }, [hass?.areas]);

    const presetMap = useMemo(() => {
        const map: {[id: string]: Preset} = {};
        presets.forEach(p => {
            map[p.id] = p;
        });
        return map;
    }, [presets]);

    // a scene that exists cannot become a time of day scene (and the other way round)
    const pickerPresets = useMemo(
        () => presets.filter(p => !p.hidden && (p.id !== DAYTIME_PRESET_ID || !draft?.scene)), [presets, draft]);

    // a new scene is named after room and preset (hooks before the early return below)
    useEffect(() => {
        if (!scene.nameAuto || !presetId) {
            return;
        }
        const presetName = presetMap[presetId]?.name;
        if (presetName) {
            patch({name: [areaName(hass, areaId), presetName].filter(Boolean).join(" ")});
        }
    }, [scene.nameAuto, presetId, areaId, presetMap]); // eslint-disable-line react-hooks/exhaustive-deps

    if (!open) {
        return null;
    }

    const setTun = (change: Partial<Tunables>) => setScene(prev => ({...prev, tun: {...prev.tun, ...change}}));
    const set: SetTunable = (key, value) => setTun({[key]: value});
    const stateName = (entityId: string) => hass?.states?.[entityId]?.attributes?.friendly_name ?? entityId;

    const preset = presetMap[presetId];
    const entityId = editing ? sceneEntityId(hass, editing.id) : undefined;
    const musicOn = presetId === MUSIC_PRESET_ID;
    const canSave = !!name.trim() && !!presetId && hasTargets(targets) && !busy;

    const tryOnLights = () => {
        if (!presetId || !hasTargets(targets)) {
            setError(t("need_targets"));
            return;
        }
        setError("");
        const {service, payload} = sceneCall(scene, sceneLights);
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
        const sceneId = editing && !asNew ? editing.id : newId();
        setBusy(true);
        setError("");
        try {
            await hass.callService("scene_studio", "save_scene", savePayload(scene, sceneLights, sceneId));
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

    const advanced = !!hass?.userData?.showAdvanced;
    const lamps: LampSettings = {
        exclude, optional, keepGroups, brightness: lightBrightness, power: scene.lightPower,
        effects: scene.lightEffects, presets: scene.lightPresets, roles: music.roles ?? {}
    };
    const changeLamps = (next: Partial<LampSettings>) => patch({
        ...(next.exclude && {exclude: next.exclude}),
        ...(next.optional && {optional: next.optional}),
        ...(next.keepGroups && {keepGroups: next.keepGroups}),
        ...(next.brightness && {lightBrightness: next.brightness}),
        ...(next.power && {lightPower: next.power}),
        ...(next.effects && {lightEffects: next.effects}),
        ...(next.presets && {lightPresets: next.presets}),
        ...(next.roles && {music: {...music, roles: next.roles}})
    });
    const ruleLights = sceneLights.filter(canHaveRules);
    const ruleLampCount = Object.keys(cleanRules((music.color_rules ?? {}) as ColorRules, sceneLights)).length;
    const toggleSection = (key: string) => setSections(prev => ({...prev, [key]: !prev[key]}));
    const edit = {t, scene, patch};
    const flowSummary = tun.dynamic ?
        (tun.dynamicPerLight ?
            t("sum_interval_range", {a: tun.dynamicIntervalMin, b: tun.dynamicIntervalMax}) :
            (tun.dynamicIntervalValue !== DEFAULT_TUNABLES.dynamicIntervalValue || tun.dynamicTransitionValue !== DEFAULT_TUNABLES.dynamicTransitionValue ?
                t("sum_interval", {n: tun.dynamicIntervalValue}) : "")) :
        (tun.customTransition ? t("sum_transition", {n: tun.customTransitionValue}) : "");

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
                        <PresetPicker
                            t={t}
                            presets={pickerPresets}
                            favoritePresets={favoritePresets}
                            presetId={presetId}
                            search={search}
                            onSearch={setSearch}
                            onPick={(id) => {
                                if (id === DAYTIME_PRESET_ID && onDaytime && draft && !editing) {
                                    onDaytime({...draft, name: scene.nameAuto ? "" : name, areaId, targets});
                                    return;
                                }
                                patch({presetId: id});
                                setPicker(false);
                            }}
                        /> :
                        lamp && lampRules && sceneLights.some(l => l.entity_id === lamp) ?
                            <CoverRuleDetail
                                t={t}
                                light={sceneLights.find(l => l.entity_id === lamp)!}
                                rules={((music.color_rules ?? {})[lamp] ?? []) as Array<ColorRule>}
                                onChange={(rules) => patch({music: {...music, color_rules: {...(music.color_rules ?? {}), [lamp]: rules}}})}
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
                                                patch({name: e.target.value, nameAuto: false});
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
                                                    <button className={"sp-chip" + (!areaId ? " active" : "")} onClick={() => patch({areaId: undefined})}>{t("room_none")}</button>
                                                    {areas.map(a => (
                                                        <button key={"area_" + a.id} className={"sp-chip" + (areaId === a.id ? " active" : "")} onClick={() => patch({areaId: a.id})}>
                                                            {a.name}
                                                        </button>
                                                    ))}
                                                </div> :
                                                <div>{areaId ? areaName(hass, areaId) : t("room_none")}</div>
                                        }
                                    </div>

                                    <TargetField hass={hass} t={t} value={targets} onChange={targets => patch({targets})}/>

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
                                        onChange={(enabled, value) => setTun({customBrightness: enabled, customBrightnessValue: value})}
                                    />

                                    <Segmented
                                        options={[{value: "once", label: t("mode_once")}, {value: "dynamic", label: t("mode_dynamic")}]}
                                        value={tun.dynamic ? "dynamic" : "once"}
                                        onChange={(v) => set("dynamic", v === "dynamic")}
                                    />

                                    <div className={"sp-sections"}>
                                        <div className={"sp-sections-hint"}>{t("sec_hint")}</div>
                                        {musicOn && <MusicSection {...edit} open={!!sections.music} onToggle={() => toggleSection("music")} hass={hass}/>}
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
                                        <ColorsSection {...edit} open={!!sections.colors} onToggle={() => toggleSection("colors")} set={set} advanced={advanced} hasGradient={sceneLights.some(l => l.gradient)}/>
                                        {
                                            (sceneLights.length > 0 || exclude.length > 0) &&
                                    <LampsSection
                                        {...edit}
                                        open={!!sections.lamps} onToggle={() => toggleSection("lamps")}
                                        hass={hass}
                                        set={set}
                                        sceneLights={sceneLights}
                                        expandable={expandable}
                                        lamps={lamps}
                                        music={musicOn}
                                        nameOf={stateName}
                                        onOpenLamp={(id) => {
                                            setLampRules(false);
                                            setLamp(id);
                                        }}
                                    />
                                        }
                                        <CanvasSection {...edit} open={!!sections.canvas} onToggle={() => toggleSection("canvas")} hass={hass} sceneLights={sceneLights} preset={preset}/>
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
                                        <AutomationSection {...edit} open={!!sections.auto} onToggle={() => toggleSection("auto")} entityId={entityId}/>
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
