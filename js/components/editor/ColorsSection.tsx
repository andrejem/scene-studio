// Added by andrejem (2026): color intensity, deep colors, shuffle, gradient lamps.

import React from "react";
import {DeepColorsField, MoreOptions, SaturationField, Section, SwitchRow} from "../Controls";
import {SetTunable} from "../../tunables";
import {SectionProps} from "./types";

export const ColorsSection: React.FunctionComponent<SectionProps & {
    set: SetTunable,
    advanced: boolean,
    /** the scene has a lamp that shows several colors at once */
    hasGradient: boolean
}> = ({t, scene, patch, open, onToggle, set, advanced, hasGradient}) => {
    const {tun} = scene;
    const summary: Array<string> = [];
    if (tun.saturation) {
        summary.push(t("sum_intensity", {v: (tun.saturation > 0 ? "+" : "") + Math.round(tun.saturation)}));
    }
    if (tun.brightenDeep) {
        summary.push(t("sum_deep_brighter"));
    }
    if (tun.lightenDeep) {
        summary.push(t("sum_deep_lighten", {v: Math.round(tun.lightenDeep)}));
    }
    if (!tun.dynamic && tun.shuffle) {
        summary.push(t("sum_shuffle"));
    }
    if (hasGradient && !scene.gradient) {
        summary.push(t("sum_gradient_off"));
    }

    return (
        <Section
            icon={"mdi:palette-outline"}
            label={t("sec_colors")}
            summary={summary.join(" · ") || t("sum_default")}
            plain={summary.length === 0}
            open={open}
            onToggle={onToggle}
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
                    value={scene.gradient}
                    onChange={gradient => patch({gradient})}
                    className={"scene-gradient"}
                />
            }
        </Section>
    );
};
