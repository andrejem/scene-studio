// Added by andrejem (2026): music scenes – speaker, auto start, what happens when the music stops.

import React, {useMemo} from "react";
import {Section, Segmented, SwitchRow, FocusField} from "../Controls";
import {MEDIA_PLAYER_ANY, MusicSettings} from "../../tunables";
import {SectionProps} from "./types";

export const MusicSection: React.FunctionComponent<SectionProps & {
    hass: any
}> = ({t, scene, patch, open, onToggle, hass}) => {
    const {music, areaId} = scene;
    const set = (change: Partial<MusicSettings>) => patch({music: {...music, ...change}});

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

    const player = music.media_player;
    const musicSummary = [
        player === MEDIA_PLAYER_ANY ? t("music_player_any") :
            (player ? hass?.states?.[player]?.attributes?.friendly_name ?? player : t("music_player_auto")),
        t(music.auto_start === "follow" ? "music_auto_follow" : music.auto_start === "always" ? "music_auto_always" : "music_auto_never")
    ].join(" · ");

    return (
        <Section
            icon={"mdi:music-note"}
            label={t("sec_music")}
            summary={musicSummary}
            open={open}
            onToggle={onToggle}
            className={"scene-music"}
        >
            <label className={"sp-field"}>
                <span className={"sp-field-label"}>{t("music_player")}</span>
                <select
                    className={"sp-input scene-music-player"}
                    value={music.media_player ?? ""}
                    onChange={(e) => set({media_player: e.target.value})}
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
                onChange={(v) => set({auto_start: v as MusicSettings["auto_start"]})}
            />
            <div className={"sp-secondary sp-small"}>
                {t(music.auto_start === "follow" ? "music_auto_help_follow" : music.auto_start === "always" ? "music_auto_help_always" : "music_auto_help_never")}
            </div>
            {
                music.auto_start !== "never" &&
                <SwitchRow
                    label={t("music_when_on")}
                    value={!!music.when_on}
                    onChange={(v) => set({when_on: v})}
                    indent
                    className={"scene-music-when-on"}
                />
            }
            <SwitchRow
                label={t("music_resume")}
                sub={t(music.resume ? "music_resume_help_on" : "music_resume_help_off")}
                value={!!music.resume}
                onChange={(v) => set({resume: v})}
                className={"scene-music-resume"}
            />
            <SwitchRow
                label={t("music_keep_on")}
                sub={t(music.keep_on ? "music_keep_on_help" : "music_end_help")}
                value={!!music.keep_on}
                onChange={(v) => set({keep_on: v})}
                className={"scene-music-keep-on"}
            />
            <FocusField t={t} value={music.focus ?? 100} onChange={(v) => set({focus: v})}/>
        </Section>
    );
};
