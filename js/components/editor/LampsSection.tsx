// Added by andrejem (2026): the lights of the scene and its light groups.

import React, {useMemo} from "react";
import {Section, SwitchRow} from "../Controls";
import {LampList, LampSettings, SceneLight, lampsSummary} from "../LampDetails";
import {SetTunable} from "../../tunables";
import {SectionProps} from "./types";

export const LampsSection: React.FunctionComponent<SectionProps & {
    hass: any,
    set: SetTunable,
    sceneLights: Array<SceneLight>,
    /** expanding groups would change the lights (Hue rooms, groups with hidden members) */
    expandable: boolean,
    lamps: LampSettings,
    music: boolean,
    nameOf: (entityId: string) => string,
    onOpenLamp: (entityId: string) => void
}> = ({t, scene, patch, open, onToggle, hass, set, sceneLights, expandable, lamps, music, nameOf, onOpenLamp}) => {
    const {tun, keepGroups} = scene;

    // groups whose lights are all in the scene can be used as one light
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

    const base = lampsSummary(t, lamps, sceneLights, music);
    const summary = tun.expandGroups
        ? (base === t("sum_default") ? t("sum_expanded") : base + " · " + t("sum_expanded"))
        : base;

    return (
        <Section
            icon={"mdi:lightbulb-multiple-outline"}
            label={t("sec_lamps")}
            summary={summary}
            plain={summary === t("sum_default")}
            open={open}
            onToggle={onToggle}
            className={"save-scene-light-brightness"}
        >
            <LampList
                t={t}
                lights={sceneLights}
                settings={lamps}
                gradientOn={scene.gradient}
                music={music}
                nameOf={nameOf}
                onOpen={onOpenLamp}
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
                                onChange={() => patch({keepGroups: [...keepGroups, group.entity_id]})}
                            />
                        ))}
                    </div>
                </div>
            }
        </Section>
    );
};
