// Added by andrejem (2026): stepping through scenes, and the entity id for automations.

import React, {useState} from "react";
import HaIcon from "../hass/building_blocks/HaIcon";
import {Section, SwitchRow} from "../Controls";
import {SectionProps} from "./types";

export const AutomationSection: React.FunctionComponent<SectionProps & {
    /** scene entity, once the scene is saved */
    entityId?: string
}> = ({t, scene, patch, open, onToggle, entityId}) => {
    const [copied, setCopied] = useState(false);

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

    return (
        <Section
            icon={"mdi:gesture-tap-button"}
            label={t("sec_automation")}
            summary={scene.skipCycle ? t("sum_skip") : t("sum_default")}
            plain={!scene.skipCycle}
            open={open}
            onToggle={onToggle}
            className={"scene-automation"}
        >
            <SwitchRow
                label={t("skip_cycle")}
                sub={t("skip_cycle_help")}
                value={scene.skipCycle}
                onChange={skipCycle => patch({skipCycle})}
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
    );
};
