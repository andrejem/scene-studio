// Added by andrejem (2026): room canvas – colors by the place of the lights in the room.

import React, {useState} from "react";
import {Section, Segmented, SwitchRow} from "../Controls";
import {SceneLight} from "../LampDetails";
import {RoomCanvas, RoomPlanDialog} from "../RoomCanvas";
import {Preset} from "../../types";
import {MUSIC_PRESET_ID, presetImage} from "../../tunables";
import {SectionProps} from "./types";

export const CanvasSection: React.FunctionComponent<SectionProps & {
    hass: any,
    sceneLights: Array<SceneLight>,
    preset?: Preset
}> = ({t, scene, patch, open, onToggle, hass, sceneLights, preset}) => {
    const {spatial, direction, pictureColors, areaId, presetId} = scene;
    const [planOpen, setPlanOpen] = useState(false);
    const [planVersion, setPlanVersion] = useState(0);
    const image = preset && presetId !== MUSIC_PRESET_ID ? presetImage(preset) : undefined;

    return (
        <Section
            icon={"mdi:floor-plan"}
            label={t("sec_canvas")}
            summary={spatial ? t(pictureColors ? "sum_canvas_picture" : "sum_canvas_on") : t("sum_canvas_off")}
            plain={!spatial}
            open={open}
            onToggle={onToggle}
            className={"scene-canvas"}
        >
            <SwitchRow label={t("spatial_switch")} value={spatial} onChange={spatial => patch({spatial})} className={"scene-spatial"}/>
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
                        onChange={v => patch({pictureColors: v === "picture"})}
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
                    image={image}
                    moving={scene.tun.dynamic}
                    direction={direction}
                    onDirection={direction => patch({direction})}
                    preview
                    onOpenPlan={() => setPlanOpen(true)}
                    version={planVersion}
                    presetId={presetId !== MUSIC_PRESET_ID ? presetId : undefined}
                    saturation={scene.tun.saturation}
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
                    image={image}
                    onClose={() => {
                        setPlanOpen(false);
                        setPlanVersion(v => v + 1);
                    }}
                />
            }
        </Section>
    );
};
