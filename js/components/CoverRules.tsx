// Added by andrejem (2026): effects and WLED presets by cover color (4.0, music scenes). A light can have
// rules "for these cover colors show this effect / preset"; each color belongs to one rule per light at most.

import React from "react";
import HaIcon from "./hass/building_blocks/HaIcon";
import {Translate} from "../i18n";
import {SceneLight} from "./LampDetails";

export type ColorGroup = "red" | "orange" | "yellow" | "green" | "turquoise" | "blue" | "purple" | "pink" | "white" | "dark";
export type ColorRule = {colors: Array<ColorGroup>, effect?: string, preset?: string};
export type ColorRules = {[entityId: string]: Array<ColorRule>};

/** The ten color groups a cover color is sorted into (the same as in cover_rules.py), with a dot to show them. */
export const COLOR_GROUPS: Array<{id: ColorGroup, dot: string}> = [
    {id: "red", dot: "#e53935"},
    {id: "orange", dot: "#fb8c00"},
    {id: "yellow", dot: "#fdd835"},
    {id: "green", dot: "#43a047"},
    {id: "turquoise", dot: "#00acc1"},
    {id: "blue", dot: "#1e88e5"},
    {id: "purple", dot: "#8e24aa"},
    {id: "pink", dot: "#ec407a"},
    {id: "white", dot: "#f5f5f5"},
    {id: "dark", dot: "#37474f"}
];

/** Lights that can have rules: those with effects of their own or with WLED presets. */
export const canHaveRules = (light: SceneLight): boolean =>
    (light.effect_list ?? []).length > 0 || (light.preset_list ?? []).length > 0;

const complete = (rule: ColorRule): boolean => rule.colors.length > 0 && !!(rule.effect || rule.preset);

/** Rules as they are saved: only complete ones, only for lights of the scene. */
export function cleanRules(rules: ColorRules, lights: Array<SceneLight>): ColorRules {
    const out: ColorRules = {};
    lights.filter(canHaveRules).forEach(light => {
        const list = (rules[light.entity_id] ?? []).filter(complete).map(rule =>
            rule.preset ? {colors: rule.colors, preset: rule.preset} : {colors: rule.colors, effect: rule.effect});
        if (list.length > 0) {
            out[light.entity_id] = list;
        }
    });
    return out;
}

export const CoverRuleList: React.FunctionComponent<{
    t: Translate,
    lights: Array<SceneLight>,
    rules: ColorRules,
    onOpen: (entityId: string) => void
}> = ({t, lights, rules, onOpen}) => {
    return (
        <div className={"sp-list scene-cover-rules"}>
            {lights.filter(canHaveRules).map(light => {
                const n = (rules[light.entity_id] ?? []).filter(complete).length;
                return (
                    <button key={"cr_" + light.entity_id} type={"button"} className={"sp-list-row sp-lamp-row scene-rule-row"} onClick={() => onOpen(light.entity_id)}>
                        <span className={"sp-lamp-name"}>{light.name}</span>
                        <span className={"sp-lamp-sum"}>{n === 0 ? "–" : n === 1 ? t("rule_count_one") : t("rule_count", {n})}</span>
                        <HaIcon icon={"mdi:chevron-right"} size={20}/>
                    </button>
                );
            })}
        </div>
    );
};

export const CoverRuleDetail: React.FunctionComponent<{
    t: Translate,
    light: SceneLight,
    rules: Array<ColorRule>,
    onChange: (rules: Array<ColorRule>) => void
}> = ({t, light, rules, onChange}) => {
    const effects = light.effect_list ?? [];
    const presets = light.preset_list ?? [];
    const used = (except: number) => new Set(rules.flatMap((rule, i) => i === except ? [] : rule.colors));
    const allUsed = used(-1).size >= COLOR_GROUPS.length;
    const update = (index: number, next: ColorRule) => onChange(rules.map((rule, i) => i === index ? next : rule));

    return (
        <div className={"sp-sheet-body sp-lamp-detail sp-rule-detail"}>
            {rules.map((rule, index) => {
                const taken = used(index);
                const value = rule.preset ? "p:" + rule.preset : rule.effect ? "e:" + rule.effect : "";
                return (
                    <div key={"rule_" + index} className={"sp-rule scene-rule"}>
                        <div className={"sp-rule-head"}>
                            <label className={"sp-field sp-grow"}>
                                <span className={"sp-field-label"}>{t("rule_show")}</span>
                                <select
                                    className={"sp-input scene-rule-show"}
                                    value={value}
                                    onChange={(e) => {
                                        const v = e.target.value;
                                        update(index, {
                                            colors: rule.colors,
                                            ...(v.startsWith("p:") ? {preset: v.slice(2)} : v.startsWith("e:") ? {effect: v.slice(2)} : {})
                                        });
                                    }}
                                >
                                    <option value={""}>{t("rule_choose")}</option>
                                    {
                                        effects.length > 0 &&
                                        <optgroup label={t("rule_effects")}>
                                            {effects.map(effect => <option key={"e:" + effect} value={"e:" + effect}>{effect}</option>)}
                                        </optgroup>
                                    }
                                    {
                                        presets.length > 0 &&
                                        <optgroup label={t("rule_presets")}>
                                            {presets.map(preset => <option key={"p:" + preset} value={"p:" + preset}>{preset}</option>)}
                                        </optgroup>
                                    }
                                </select>
                            </label>
                            <button
                                type={"button"}
                                className={"sp-icon-btn scene-rule-remove"}
                                title={t("rule_remove")}
                                aria-label={t("rule_remove")}
                                onClick={() => onChange(rules.filter((_r, i) => i !== index))}
                            >
                                <HaIcon icon={"mdi:close"} size={20}/>
                            </button>
                        </div>
                        <span className={"sp-field-label"}>{t("rule_colors")}</span>
                        <div className={"sp-chips wrap"}>
                            {COLOR_GROUPS.map(group => {
                                const active = rule.colors.includes(group.id);
                                return (
                                    <button
                                        key={group.id}
                                        type={"button"}
                                        className={"sp-chip small sp-color-chip" + (active ? " active" : "")}
                                        aria-pressed={active}
                                        disabled={taken.has(group.id)}
                                        onClick={() => update(index, {
                                            ...rule,
                                            colors: active ? rule.colors.filter(c => c !== group.id) : [...rule.colors, group.id]
                                        })}
                                    >
                                        <span className={"sp-color-dot"} style={{background: group.dot}}/>
                                        {t(("color_" + group.id) as "color_red")}
                                    </button>
                                );
                            })}
                        </div>
                    </div>
                );
            })}
            <button
                type={"button"}
                className={"sp-btn text scene-rule-add"}
                disabled={allUsed}
                onClick={() => onChange([...rules, {colors: []}])}
            >
                <HaIcon icon={"mdi:plus"} size={20}/> {t("rule_add")}
            </button>
            <div className={"sp-secondary sp-small"}>{t("rule_help")}</div>
        </div>
    );
};
