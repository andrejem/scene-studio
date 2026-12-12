// Added by andrejem (2026): light details of a scene (4.0). The editor shows one short row per light
// (what differs from the scene), the settings of one light have their own mask: scene color, effect,
// WLED preset or off, own brightness, optional, don't control.

import React, {useMemo, useState} from "react";
import HaIcon from "./hass/building_blocks/HaIcon";
import {Translate} from "../i18n";
import {Segmented, SwitchRow} from "./Controls";

export type SceneLight = {
    entity_id: string,
    name: string,
    optional: boolean,
    power_only?: boolean,
    gradient?: boolean,
    soft_fade?: string | null,
    effect_list?: Array<string>,
    /** presets saved on the WLED device of this light (4.0) */
    preset_list?: Array<string>
};

export type LampMode = "scene" | "effect" | "preset" | "off";
export type LampRole = "main" | "accent";
export type LampPower = "on" | "off";

/** What the lights of a scene do differently from the scene itself. */
export type LampSettings = {
    exclude: Array<string>,
    optional: Array<string>,
    keepGroups: Array<string>,
    brightness: {[entityId: string]: number},
    power: Record<string, LampPower>,
    effects: {[entityId: string]: string},
    presets: {[entityId: string]: string},
    roles: {[entityId: string]: LampRole}
};

export function lampMode(s: LampSettings, entityId: string): LampMode {
    if (s.brightness[entityId] === 0) {
        return "off";
    }
    if (s.presets[entityId] !== undefined) {
        return "preset";
    }
    if (s.effects[entityId] !== undefined) {
        return "effect";
    }
    return "scene";
}

const without = <T, >(map: {[key: string]: T}, key: string): {[key: string]: T} => {
    const next = {...map};
    delete next[key];
    return next;
};

function lampPower(s: LampSettings, entityId: string): LampPower | "" {
    return s.power[entityId] ?? (s.brightness[entityId] === 0 ? "off" : "");
}

const POWER_LABELS = {"": "lamp_power_unchanged", on: "lamp_power_on", off: "lamp_power_off"} as const;

/** One line: what this light does in the scene. */
export function lampSummary(t: Translate, s: LampSettings, light: SceneLight, gradientOn: boolean, music: boolean): string {
    const e = light.entity_id;
    if (light.power_only) {
        return t(POWER_LABELS[lampPower(s, e)]);
    }
    const parts: Array<string> = [];
    const mode = lampMode(s, e);
    if (mode === "off") {
        parts.push(t("light_off"));
    } else if (mode === "preset" && s.presets[e]) {
        parts.push(t("lamp_preset_sum", {name: s.presets[e]}));
    } else if (mode === "effect" && s.effects[e]) {
        parts.push(t("lamp_effect_sum", {name: s.effects[e]}));
    } else if (typeof s.brightness[e] === "number") {
        parts.push(s.brightness[e] + " %");
    }
    if (music && s.roles[e]) {
        parts.push(t(s.roles[e] === "main" ? "music_role_main" : "music_role_accent"));
    }
    if (s.optional.includes(e)) {
        parts.push(t("lamp_optional"));
    }
    if (s.keepGroups.includes(e)) {
        parts.push(t("as_one_light"));
    }
    if (light.gradient && gradientOn && mode === "scene") {
        parts.push(t("gradient_badge"));
    }
    return parts.length > 0 ? parts.join(" · ") : t("lamp_as_scene");
}

/** Summary of the whole section while it is closed: only what differs from the scene. */
export function lampsSummary(t: Translate, s: LampSettings, lights: Array<SceneLight>, music: boolean): string {
    const ids = lights.filter(l => !l.power_only).map(l => l.entity_id);
    const power = lights.filter(l => l.power_only).map(l => lampPower(s, l.entity_id));
    const count = (test: (e: string) => boolean) => ids.filter(test).length;
    const parts: Array<string> = [];
    const add = (n: number, key: "sum_n_effect" | "sum_n_preset" | "sum_n_bri" | "sum_n_on" | "sum_n_off" | "sum_n_optional" | "sum_n_out" | "sum_n_main" | "sum_n_accent") => {
        if (n > 0) {
            parts.push(t(key, {n}));
        }
    };
    add(count(e => lampMode(s, e) === "effect" && !!s.effects[e]), "sum_n_effect");
    add(count(e => lampMode(s, e) === "preset" && !!s.presets[e]), "sum_n_preset");
    add(count(e => lampMode(s, e) === "scene" && typeof s.brightness[e] === "number"), "sum_n_bri");
    add(power.filter(action => action === "on").length, "sum_n_on");
    add(count(e => lampMode(s, e) === "off") + power.filter(action => action === "off").length, "sum_n_off");
    add(count(e => s.optional.includes(e)), "sum_n_optional");
    add(s.exclude.length, "sum_n_out");
    if (music) {
        add(count(e => s.roles[e] === "main"), "sum_n_main");
        add(count(e => s.roles[e] === "accent"), "sum_n_accent");
    }
    return parts.length > 0 ? parts.join(" · ") : t("sum_default");
}

export const LampList: React.FunctionComponent<{
    t: Translate,
    lights: Array<SceneLight>,
    settings: LampSettings,
    gradientOn: boolean,
    music: boolean,
    nameOf: (entityId: string) => string,
    onOpen: (entityId: string) => void
}> = ({t, lights, settings, gradientOn, music, nameOf, onOpen}) => {
    const [search, setSearch] = useState("");
    const rows = useMemo(() => {
        const q = search.trim().toLowerCase();
        const all = [
            ...lights.map(l => ({id: l.entity_id, name: l.name, light: l as SceneLight | undefined})),
            ...settings.exclude.filter(e => !lights.some(l => l.entity_id === e)).map(e => ({id: e, name: nameOf(e), light: undefined}))
        ];
        return q ? all.filter(r => r.name.toLowerCase().includes(q)) : all;
    }, [lights, settings.exclude, search]); // eslint-disable-line react-hooks/exhaustive-deps

    return (
        <>
            <label className={"sp-search scene-light-search"}>
                <HaIcon icon={"mdi:magnify"} size={20}/>
                <input type={"search"} placeholder={t("soft_fade_search")} value={search} onChange={(e) => setSearch(e.target.value)}/>
            </label>
            <div className={"sp-list scene-lights"}>
                {rows.map(row => (
                    <button
                        key={"lamp_" + row.id}
                        type={"button"}
                        className={"sp-list-row sp-lamp-row scene-light-row" + (row.light ? "" : " muted")}
                        onClick={() => onOpen(row.id)}
                    >
                        <span className={"sp-lamp-name"}>{row.name}</span>
                        <span className={"sp-lamp-sum"}>
                            {row.light ? lampSummary(t, settings, row.light, gradientOn, music) : t("lamp_not_controlled")}
                        </span>
                        <HaIcon icon={"mdi:chevron-right"} size={20}/>
                    </button>
                ))}
                {rows.length === 0 && <div className={"sp-list-row sp-secondary"}>{t("nothing_found")}</div>}
            </div>
        </>
    );
};

/** A long list to pick one entry from (effects, presets), with search. */
const PickList: React.FunctionComponent<{
    t: Translate,
    options: Array<string>,
    value: string,
    onChange: (value: string) => void,
    className: string
}> = ({t, options, value, onChange, className}) => {
    const [search, setSearch] = useState("");
    const q = search.trim().toLowerCase();
    const shown = q ? options.filter(o => o.toLowerCase().includes(q)) : options;
    return (
        <>
            <label className={"sp-search"}>
                <HaIcon icon={"mdi:magnify"} size={20}/>
                <input type={"search"} placeholder={t("search_plain")} value={search} onChange={(e) => setSearch(e.target.value)}/>
            </label>
            <div className={"sp-list sp-pick-list " + className}>
                {shown.map(option => (
                    <button
                        key={option}
                        type={"button"}
                        role={"option"}
                        aria-selected={option === value}
                        className={"sp-list-row sp-pick-row" + (option === value ? " active" : "")}
                        onClick={() => onChange(option)}
                    >
                        <span className={"sp-grow"}>{option}</span>
                        {option === value && <HaIcon icon={"mdi:check"} size={20}/>}
                    </button>
                ))}
                {shown.length === 0 && <div className={"sp-list-row sp-secondary"}>{t("nothing_found")}</div>}
            </div>
        </>
    );
};

export const LampDetail: React.FunctionComponent<{
    t: Translate,
    entityId: string,
    light?: SceneLight,          // undefined: the light is not controlled by the scene
    settings: LampSettings,
    music: boolean,
    /** brightness of the scene in percent: what the slider shows while the light follows the scene */
    sceneBrightness?: number,
    onChange: (next: Partial<LampSettings>) => void
}> = ({t, entityId, light, settings, music, sceneBrightness, onChange}) => {
    const s = settings;
    const excluded = s.exclude.includes(entityId);
    const isOptional = s.optional.includes(entityId);
    const isGroup = s.keepGroups.includes(entityId);
    const mode = lampMode(s, entityId);
    const effects = light?.effect_list ?? [];
    const presets = light?.preset_list ?? [];
    const own = s.brightness[entityId];

    const setMode = (next: LampMode) => {
        const brightness = next === "off" ? {...s.brightness, [entityId]: 0} :
            (mode === "off" || next !== "scene" ? without(s.brightness, entityId) : s.brightness);
        onChange({
            brightness,
            effects: next === "effect" ? {...s.effects, [entityId]: s.effects[entityId] ?? ""} : without(s.effects, entityId),
            presets: next === "preset" ? {...s.presets, [entityId]: s.presets[entityId] ?? ""} : without(s.presets, entityId)
        });
    };

    const setExcluded = (value: boolean) => {
        onChange(value ?
            {exclude: [...s.exclude, entityId], optional: s.optional.filter(e => e !== entityId)} :
            {exclude: s.exclude.filter(e => e !== entityId)});
    };

    const setPower = (action: string) => {
        onChange({
            power: action === "on" || action === "off" ? {...s.power, [entityId]: action} : without(s.power, entityId),
            brightness: without(s.brightness, entityId),
            optional: s.optional.filter(e => e !== entityId),
            effects: without(s.effects, entityId),
            presets: without(s.presets, entityId)
        });
    };

    const modes: Array<{value: string, label: string}> = [{value: "scene", label: t("lamp_mode_scene")}];
    // optional lights join later with the colors of the scene: no effect or preset for them
    if (effects.length > 0 && !isOptional) {
        modes.push({value: "effect", label: t("lamp_mode_effect")});
    }
    if (presets.length > 0 && !isOptional) {
        modes.push({value: "preset", label: t("lamp_mode_preset")});
    }
    modes.push({value: "off", label: t("lamp_mode_off")});

    return (
        <div className={"sp-sheet-body sp-lamp-detail"}>
            {
                !excluded && light?.power_only &&
                <div className={"sp-field"}>
                    <span className={"sp-field-label"}>{t("lamp_power_at_start")}</span>
                    <Segmented
                        className={"scene-light-power"}
                        options={Object.entries(POWER_LABELS).map(([value, label]) => ({value, label: t(label)}))}
                        value={lampPower(s, entityId)}
                        onChange={setPower}
                    />
                </div>
            }
            {
                !excluded && light && !light.power_only &&
                <>
                    <div className={"sp-field"}>
                        <span className={"sp-field-label"}>{t("lamp_shows")}</span>
                        <Segmented className={"scene-light-mode"} options={modes} value={mode} onChange={(v) => setMode(v as LampMode)}/>
                    </div>
                    {
                        mode === "effect" &&
                        <PickList
                            t={t}
                            className={"scene-light-effect"}
                            options={effects}
                            value={s.effects[entityId] ?? ""}
                            onChange={(v) => onChange({effects: {...s.effects, [entityId]: v}})}
                        />
                    }
                    {
                        mode === "preset" &&
                        <PickList
                            t={t}
                            className={"scene-light-preset"}
                            options={presets}
                            value={s.presets[entityId] ?? ""}
                            onChange={(v) => onChange({presets: {...s.presets, [entityId]: v}})}
                        />
                    }
                    {(mode === "effect" || mode === "preset") && <div className={"sp-secondary sp-small"}>{t("lamp_replaces")}</div>}
                    {
                        (mode === "scene" || mode === "off") &&
                        <div className={"sp-field scene-light-brightness"}>
                            <div className={"sp-field-head"}>
                                <span>{t("lamp_own_brightness")}</span>
                                <span className={"sp-secondary"}>
                                    {
                                        mode === "off" ?
                                            <span className={"sp-strong sp-text"}>{t("light_off")}</span> :
                                            typeof own === "number" ?
                                                <>
                                                    <span className={"sp-strong sp-text"}>{own} %</span>
                                                    <button className={"sp-link"} onClick={() => onChange({brightness: without(s.brightness, entityId)})}>
                                                        {t("lamp_as_scene")}
                                                    </button>
                                                </> :
                                                <span>{sceneBrightness !== undefined ? `${sceneBrightness} % · ` : ""}{t("lamp_as_scene")}</span>
                                    }
                                </span>
                            </div>
                            {/* 0 % is "off when the scene starts": the slider and the choice above stay in step (4.3) */}
                            <input
                                type={"range"}
                                className={"sp-range" + (mode === "scene" && typeof own === "number" ? "" : " off")}
                                min={0}
                                max={100}
                                step={1}
                                value={mode === "off" ? 0 : typeof own === "number" ? own : (sceneBrightness ?? 100)}
                                aria-label={t("lamp_own_brightness")}
                                onChange={(e) => {
                                    const value = Number(e.target.value);
                                    if (value <= 0) {
                                        setMode("off");
                                    } else {
                                        onChange({brightness: {...s.brightness, [entityId]: value}});
                                    }
                                }}
                            />
                        </div>
                    }
                    {
                        music &&
                        <div className={"sp-field"}>
                            <span className={"sp-field-label"}>{t("lamp_role")}</span>
                            <Segmented
                                className={"scene-light-role"}
                                options={[
                                    {value: "", label: t("lamp_role_none")},
                                    {value: "main", label: t("music_role_main")},
                                    {value: "accent", label: t("music_role_accent")}
                                ]}
                                value={s.roles[entityId] ?? ""}
                                onChange={(v) => onChange({roles: v ? {...s.roles, [entityId]: v as LampRole} : without(s.roles, entityId)})}
                            />
                            <div className={"sp-secondary sp-small"}>
                                {t(s.roles[entityId] === "accent" ? "music_role_accent_help" : "music_role_main_help")}
                            </div>
                        </div>
                    }
                    <div className={"sp-options"}>
                        <SwitchRow
                            label={t("lamp_optional")}
                            sub={t("lamp_optional_sub")}
                            value={isOptional}
                            className={"scene-light-optional"}
                            onChange={(v) => onChange(v ?
                                {optional: [...s.optional, entityId], effects: without(s.effects, entityId), presets: without(s.presets, entityId)} :
                                {optional: s.optional.filter(e => e !== entityId)})}
                        />
                    </div>
                </>
            }
            <div className={"sp-options"}>
                {
                    !excluded && light && isGroup &&
                    <SwitchRow
                        label={t("as_one_light")}
                        sub={t("as_one_light_help")}
                        value={true}
                        className={"scene-light-split"}
                        onChange={() => onChange({keepGroups: s.keepGroups.filter(e => e !== entityId)})}
                    />
                }
                <SwitchRow
                    label={t("leave_out")}
                    sub={t("lamp_exclude_sub")}
                    value={excluded}
                    className={"scene-light-exclude"}
                    onChange={setExcluded}
                />
            </div>
        </div>
    );
};
